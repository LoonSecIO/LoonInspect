"""Every route the app serves, asked the tenancy contract's questions against a real Postgres.

The routes are `app.routes`, walked at collection with FastAPI's own walk of included routers, so a route
added tomorrow is swept the day it lands and nothing here names a count. tests/test_tenancy_sweep.py pins
the boundary by hand for the routes it names; its two tenants and their rows are reused here, and `_seed`
adds, for this module's run, the rows a parameter names that the seed lacks.

- Signed out: 401 or 404, never a success and never a 5xx, unless app.core.auth's own allowlist
  (`is_public_path`, read here rather than copied) makes the path public.
- As one tenant, naming one of the other's rows wherever a request carries its id (path, query or body,
  one id at a time, everything else the asker's own): byte for byte the answer an id nobody holds gets,
  and 404 when the id is in the path or a required query parameter; the other tenant's row, with every
  row that points at it, unchanged; and no read carries a string only the other tenant holds. Both
  directions: the operational tenant is where an unbound request lands, so a second tenant asking for
  its ids is the sharper probe.
- As a tenant against its own ids: a success, or the designed refusal STOPS lists; and once the lane's
  writes are done, every row the other tenant holds is as it was, including settings named by a key every
  tenant shares (a flag, a provider), which no id names for the lane above to ask.
- Signed in, in every lane: never a 5xx, and the request reaches its handler — neither the gate's refusal
  nor FastAPI's own 422, whose list of fields means this file's body or value is wrong.

Sessions are minted in their tenant, as tests/test_identity_resolution_db.py mints them, and nothing a
route sends leaves the process. The own lane acts as the second tenant, which only the tenancy sweep
shares; a write there acts on a row made for it, and what the sweep makes is tidied away either side of
the module. SKIP holds what a lane cannot drive, with the reason; STOPS, the own lane's routes that end at
a designed refusal; KNOWN, crashes that are not tenancy ones, as strict xfails, so any other answer turns
this file red.
"""

from __future__ import annotations

import os
import re
import typing
import uuid as uuidlib
from contextlib import asynccontextmanager
from datetime import UTC, datetime

import httpx
import pytest
import pytest_asyncio
from fastapi.encoders import jsonable_encoder
from fastapi.routing import APIRoute, iter_route_contexts
from pydantic import BaseModel
from sqlalchemy import delete, select, text

from app.core.auth import MFA_ENROLMENT_REQUIRED, is_public_path
from app.main import app
from tests.test_tenancy_sweep import ADMIN1, ADMIN2, two_tenant_rows

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]

# The model of the tenant's row each id names, by the key the `tenants` fixture holds it under.
OWNED = {
    "account_id": "Account",
    "case_id": "SubmissionCase",
    "promotion_id": "AppPromotion",
    "collection_id": "Collection",
    "connection_id": "MdmConnection",
    "destination_id": "Destination",
    "device_id": "Device",
    "job_id": "Run",
    "span_id": "ObservationSpan",
    "change_id": "DeviceChange",
    "tenant_id": "Tenant",
    "token_id": "ApiToken",
    "plan_id": "ApplicationPatchPlan",
    "passkey_id": "AuthIdentity",  # one of the caller's own passkeys (#955)
    "order_id": "AgentOrder",  # a standing order the tenant's admin kept (#1169)
}
# A parameter naming one of those rows by another name or spelling: (its OWNED key, its value as a template
# over the `tenants` fixture's keys).
ALIASES = {
    "mdm_connection_id": ("connection_id", "{connection_id}"),
    "point": ("span_id", "s:{span_id}"),  # an observation, as /history spells one
    "subject_id": ("device_id", "{subject}"),  # the device, by the Jamf id the change feed names it by
}
# Parameters that name no tenant's row: one value any tenant may send.
SHARED = {
    "definition_id": "route-sweep",
    "group_id": "route-sweep",
    "revision": 1,
    "app": "route-sweep",  # an app in LoonSec's patch-policy data (#614): global, like the document itself
    "app_hash": "0" * 32,  # an installed app (#899): a hash of its name and bundle ID, alike in every tenant
    "bundle_id": "com.example.sweep",
    "client_id": "c",
    "full_path": "devices",
    "key": "jamf_patch",
    "provider": "openai_compatible",
    # An agent's run (#1169). No tenant's row here: a run is read by the person who asked alone, and the
    # sweep's tenants have the switch off, so each route is refused before a run is read
    # (tests/agent/test_agent_route_db.py holds who reads one, with the switch on). A keep of a standing order
    # names one in its body, and is refused at the orders' switch the same way.
    "run_id": "00000000-0000-4000-8000-00000000a6e7",
    "slot": "security.firewallEnabled",  # a history value every layout can name (#617)
    "slug": "route-sweep",  # a Fleet catalog title (#838): global, like Jamf's patch titles
    "title_id": "route-sweep",
    "vuln_id": "CVE-2024-3094",
}
# An id's name. A parameter carrying one, in the path, the query or the body, and every path or required
# query parameter, is in one of the three tables above, or `test_every_parameter_has_a_value` fails.
ID = re.compile(r"(?:^|_)ids?$")
PASSWORD = "route-sweep-password"
JAMF = {"provider": "jamf", "baseUrl": "https://192.0.2.10"}
MODEL = {"provider": "openai_compatible", "baseUrl": "https://192.0.2.10/v1"}
HOURLY = {"frequency": "hourly", "atMinute": 5, "timezone": "UTC"}
SUBMISSION = {"kind": "coverage", "appName": "Route Sweep", "platform": "macos", "versions": ["1.0"]}
# A body each route accepts, by "METHOD path", ids aside: those come from the tables above. A route with a
# required body and no entry sends `{}`. Harmless to the own lane's tenant: renames none of its rows, and
# sets nothing the other lanes rely on.
BODIES: dict[str, dict] = {
    "PUT /api/attributes/ea/{connection_id}/{definition_id}/chartability": {"chartable": False},
    "POST /api/application-patch-plans/propose-scope": {"question": "Managed Macs"},
    "POST /api/application-patch-plans": {"appHashes": ["0" * 32], "title": "route sweep patch plan"},
    "PATCH /api/application-patch-plans/{plan_id}": {"revision": 1, "owner": "route sweep"},
    "POST /api/auth/setup": {"claimToken": "x", "email": "setup@sweep.example.com", "displayName": "s", "password": PASSWORD},
    "POST /api/auth/login": {"email": ADMIN2[0], "password": ADMIN2[1]},
    "POST /api/auth/login/mfa": {"challenge": "route-sweep", "code": "000000"},
    "POST /api/auth/change-password": {"currentPassword": "not-the-password", "newPassword": PASSWORD},
    "POST /api/auth/mfa/confirm": {"code": "no-digits"},  # never a code: a random secret could accept "000000"
    "POST /api/auth/mfa/recovery-codes": {"code": "no-digits"},
    # A passkey's answer the sweep has no key to sign (#955): read, and refused as unreadable.
    "POST /api/auth/login/passkey": {"credential": {}},
    "POST /api/auth/passkeys/options": {"currentPassword": "not-the-password"},
    "POST /api/auth/passkeys": {"name": "route sweep", "credential": {}},
    "POST /api/accounts": {"email": "route-sweep@sweep.example.com", "displayName": "route sweep", "password": PASSWORD},
    "POST /api/accounts/{account_id}/reset-password": {"newPassword": PASSWORD},
    "POST /api/auth/tokens": {"name": "route sweep"},
    "PATCH /api/mcp/settings": {"enabled": False},
    "POST /api/mcp/test": {"token": "not-an-mcp-credential"},
    "POST /api/mdm/connections": {"name": "route sweep", **JAMF, "credentials": {"clientId": "c", "clientSecret": "s"}},
    "POST /api/mdm/connections/test": JAMF,
    "POST /api/mdm/connections/{connection_id}/collections": {"name": "route sweep", "kind": "catalog", **HOURLY},
    "POST /api/changes/prompt": {"question": "What changed?"},
    "POST /api/agent/runs": {"question": "How many Macs are there?"},
    "POST /api/destinations": {"name": "route sweep", "url": "https://siem.sweep.example/hook"},
    "PUT /api/settings/patching-policy": {"statement": "Patch within thirty days."},
    "PUT /api/settings/mfa-policy": {"mfaRequired": "off"},
    "POST /api/system/ai/ollama/preview": {**MODEL, "model": "qwen", "ollamaPolicy": {"preferences": ["gemma"]}},
    "POST /api/system/ai/models": MODEL,
    "POST /api/system/ai/test": {**MODEL, "model": "m", "prompt": "hi"},
    "PUT /api/system/ai/configs/{provider}": {"baseUrl": MODEL["baseUrl"], "model": "m"},
    "PUT /api/settings/patching-policy/overrides/{title_id}": {"exempt": True},
    "PUT /api/devices/{device_id}/history/preferences": {"slots": []},
    "PATCH /api/feature-flags/{key}": {"enabled": False},
    "POST /api/vulnerabilities/prompt": {"question": "What is exposed?"},
    "POST /api/system/data-sharing/exclusion-ranking": {"provider": "openai_compatible"},
    "POST /api/system/intelligence/activate": {"secret": "route-sweep"},
    "POST /api/submissions/preview": SUBMISSION,
    "POST /api/submissions": SUBMISSION,
    "POST /api/system/data-sharing/promotions": {"keyTitle": "v1:" + "0" * 64},
}
# What app.core.auth's gate answers before any handler runs; the own lane's admin must never hear it.
GATE = {"Not authenticated", "Insufficient permissions", "Invalid CSRF token", MFA_ENROLMENT_REQUIRED}
# A lane a route is not driven in, with the reason; keyed (lane, test id).
SKIP: dict[tuple[str, str], str] = {}
# A lane a route crashes in for a reason that is not tenancy: a strict xfail on exactly that crash, so a fix
# that answers anything else, another 5xx included, turns this file red until its entry goes. Keyed
# (lane, test id).
KNOWN: dict[tuple[str, str], str] = {}
# The own lane's routes that end at a designed refusal, by what the second tenant lacks for their main path.
# Asserted both ways: a route that starts refusing, or stops, moves in or out of this table.
STOPS = {
    "the connection has no observed group definition": ["GET /api/groups/{connection_id}/{group_id}"],
    "the shared key is not an inventory attribute": [
        "GET /api/attributes/{key}",
        "GET /api/attributes/{key}/breakdown",
        "GET /api/attributes/{key}/history",
        "GET /api/attributes/{key}/script",
    ],
    "the connection has no observed EA definition": ["PUT /api/attributes/ea/{connection_id}/{definition_id}/chartability"],
    "a credential the sweep does not hold: a password, code, sign-in challenge or webhook secret": [
        "POST /api/auth/login",  # the second tenant signs in by a minted session only (tests/test_tenancy_sweep.py)
        *("POST /api/auth/login/mfa", "POST /api/auth/change-password", "POST /api/auth/mfa/confirm"),
        "POST /webhooks/jamf/{connection_id}",
        "POST /api/mcp/test",
        *("POST /api/auth/login/passkey", "POST /api/auth/passkeys/options", "POST /api/auth/passkeys"),
    ],
    "setup is done, and the account holds no second factor and no passkey": [
        *("POST /api/auth/setup", "POST /api/auth/mfa/recovery-codes", "DELETE /api/accounts/{account_id}/mfa"),
        "DELETE /api/accounts/{account_id}/passkeys",
    ],
    "AI features are off and no provider is saved": [
        "GET /api/system/ai/usage",
        "POST /api/system/ai/ollama/preview",
        *("GET /api/system/ai/providers", "GET /api/system/ai/host", "POST /api/system/ai/models", "POST /api/system/ai/test"),
        *("GET /api/system/ai/apple/requirements", "POST /api/system/ai/apple/requirements/check"),
        *("PUT /api/system/ai/configs/{provider}", "DELETE /api/system/ai/configs/{provider}"),
        *("POST /api/system/data-sharing/exclusion-ranking", "POST /api/changes/prompt"),
        "POST /api/settings/patching-policy/rule/draft",
        "POST /api/application-patch-plans/propose-scope",
    ],
    "no vulnerability corpus is loaded": ["POST /api/vulnerabilities/prompt", "GET /api/vulnerabilities/{vuln_id}"],
    "the paid preview is off": [
        *("POST /api/system/intelligence/activate", "POST /api/system/intelligence/rotate"),
        *("POST /api/system/intelligence/refresh", "POST /api/submissions/preview", "POST /api/submissions"),
    ],
    "sharing is off": [
        "POST /api/system/data-sharing/send",
        "GET /api/patch-policy/walk",  # LoonSec's patch-policy data answers only a tenant that shares (#614)
    ],
    "promoting applications is switched off": ["POST /api/system/data-sharing/promotions"],
    "no Jamf patch title: titles are global, and the sweep loads none": [
        *("GET /api/jamf-patch/titles/{title_id}", "PUT /api/settings/patching-policy/overrides/{title_id}"),
    ],
    "the SOFA release feed is unreachable in the offline sweep": ["POST /api/os-posture/refresh"],
    "the patch catalog is unreachable: the sweep opens no connections, and the sync's first read is of it": [
        "POST /api/jamf-patch/sync",
    ],
    "the connection holds no Jamf credential": ["POST /api/devices/{device_id}/refresh"],
    "the Fleet catalog flag is off: each is refused at the flag, before anything asks GitHub or an AI provider": [
        *("POST /api/fleet-catalog/refresh", "GET /api/fleet-catalog/{slug}/history", "POST /api/fleet-catalog/{slug}/history"),
        *("GET /api/fleet-catalog/migration/apps/{app_hash}", "GET /api/fleet-catalog/migration/titles/{slug}"),
        *("GET /api/fleet-catalog/briefing", "POST /api/fleet-catalog/briefing"),
    ],
    "the agent's switch is off: each is refused at the switch, before a run is started, read or stopped": [
        *("POST /api/agent/runs", "GET /api/agent/runs/{run_id}", "POST /api/agent/runs/{run_id}/stop"),
    ],
    # The other five of the orders' routes read no switch: a list, a delete, an order's findings and the
    # administrator's list and stop answer (tests/agent/test_agent_order_routes_db.py holds each with the switch on).
    "standing orders are off: a keep, and a renewal of the caller's own order, are refused at the switch": [
        *("POST /api/agent/orders", "POST /api/agent/orders/{order_id}/renew"),
    ],
    # LoonInspect.app's shell asks it with a token no session holds; on a container it is not there (#1089).
    "the sweep is no Mac app's shell": [
        "GET /api/shell/runs-in-progress",
        *("POST /api/shell/hold-new-runs", "DELETE /api/shell/hold-new-runs"),
    ],
}
STOPPED = {route: why for why, routes in STOPS.items() for route in routes}


class Crash(AssertionError):
    """A 500 with Starlette's own body: an exception no handler caught."""


def _walk() -> list[tuple[str, str, APIRoute]]:
    """(method, path, route) for every route `app.routes` serves, included routers walked."""
    return [
        (method, context.path, context.original_route)
        for context in iter_route_contexts(app.routes)
        if isinstance(context.original_route, APIRoute)
        for method in sorted(context.methods)
    ]


ROUTES = _walk()


def _params(path: str, route: APIRoute) -> list[tuple[str, str, str, bool]]:
    """(where, name, its name on the wire, required) for each parameter this file gives a value: every path
    and required query one, and, query or body, every one with an id's name or naming a tenant's row."""
    body = route.body_field.field_info.annotation if route.body_field else None
    model = next((t for t in (body, *typing.get_args(body)) if isinstance(t, type) and issubclass(t, BaseModel)), None)
    every = [
        *(("path", name, name, True) for name in re.findall(r"{(\w+)", path)),
        *(("query", p.name, p.alias, p.field_info.is_required()) for p in route.dependant.query_params),
        *(("body", name, f.alias or name, f.is_required()) for name, f in (model.model_fields if model else {}).items()),
    ]
    return [p for p in every if (p[0] != "body" and p[3]) or ID.search(p[1]) or p[1] in OWNED.keys() | ALIASES.keys()]


def _probes(path: str, route: APIRoute) -> list[tuple[str, str, str, bool]]:
    """The parameters naming a tenant's row: each is asked across tenants on its own."""
    return [p for p in _params(path, route) if p[1] in OWNED.keys() | ALIASES.keys()]


def _public(path: str) -> bool:
    return is_public_path(re.sub(r"{\w+(?::\w+)?}", "1", path))


def _cases(lane: str, items: list[tuple]) -> list:
    cases = []
    for method, path, route, *probe in items:
        case = f"{method} {path}" + "".join(f" {where}:{wire}" for where, _, wire, _ in probe if where != "path")
        marks = [pytest.mark.skip(reason=SKIP[lane, case])] if (lane, case) in SKIP else []
        marks += [pytest.mark.xfail(strict=True, raises=Crash, reason=KNOWN[lane, case])] if (lane, case) in KNOWN else []
        cases.append(pytest.param(method, path, route, *probe, id=case, marks=marks))
    return cases


# --- the walk, checked ---------------------------------------------------------------


async def test_the_walk_reaches_every_route_the_api_documents() -> None:
    """A vacuity guard: a walk that missed the included routers would pass every lane below."""
    documented = {(m.upper(), p) for p, ops in app.openapi()["paths"].items() for m in ops}
    assert documented <= {(method, re.sub(r":\w+}", "}", path)) for method, path, _ in ROUTES}
    # MCP's ASGI transport speaks JSON-RPC rather than REST. Its authentication,
    # tenant isolation and protocol matrix are exercised in test_mcp_db.py.
    transports = {
        (type(c.original_route).__name__, c.path)
        for c in iter_route_contexts(app.routes)
        if not isinstance(c.original_route, APIRoute)
    }
    assert transports == {("Route", "/mcp"), ("Route", "/mcp/")}, f"uncovered non-REST routes: {transports}"


async def test_every_entry_names_a_route() -> None:
    """An entry for a route that is gone, or misspelt, would be asked nothing."""
    served = {f"{m} {p}" for m, p, _ in ROUTES}
    named = {" ".join(case.split(" ")[:2]) for _, case in (*SKIP, *KNOWN)} | STOPPED.keys() | BODIES.keys()
    assert named <= served, sorted(named - served)


async def test_every_parameter_has_a_value() -> None:
    """Every path and required query parameter, and every one with an id's name, names a tenant's row or
    none: a route that brings a new one fails here until someone decides which."""
    known = OWNED.keys() | ALIASES.keys() | SHARED.keys()
    missing = {f"{m} {p}": sorted({name for _, name, _, _ in _params(p, r)} - known) for m, p, r in ROUTES}
    assert not {route: names for route, names in missing.items() if names}, "add each to OWNED, ALIASES or SHARED"


# --- the plumbing ----------------------------------------------------------------------


@pytest.fixture(autouse=True)
def offline(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every real connection refused, as an unreachable host refuses it: a route that calls out meets that."""

    async def refused(self, request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("the route sweep opens no connections", request=request)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", refused)


async def _order(tenant: dict) -> uuidlib.UUID:
    """A standing order of the tenant's admin (#1169): kept by the product's own `orders.keep` from an answered
    run of theirs that the run's own writes made (tests/agent/test_agent_orders_db.py's `answered`)."""
    from dataclasses import replace

    from app.agent import orders
    from app.core.database import session_for_tenant
    from tests.agent.test_agent_orders_db import answered, author

    async with session_for_tenant(tenant["tenant_id"]) as db:
        by = replace(author(tenant["account_id"]), home_tenant_id=tenant["tenant_id"], label="route sweep")
        return (await orders.keep(db, await answered(db, tenant["account_id"]), by)).id


async def _seed(tenant: dict) -> dict:
    """What this module adds to a tenant while it runs: an observation of the device and a change found in
    it, the rows /history's `point` and the change feed's subjectId and spanId name; and a stored client
    secret on the connection, which is what POST /api/mdm/connections/test reads of a connection it names
    (with no client id beside it, nothing can call out with it); and a standing order its admin kept."""
    from app.core.database import session_for_tenant
    from app.core.patch_plans import build_snapshot
    from app.mdm.jamf.contract import digest
    from app.models.schema import ApplicationPatchPlan, Device, DeviceChange, MdmConnection, ObservationSpan
    from app.schemas.patch_plans import BuildPlan

    now, secret = datetime.now(UTC), '{"client_secret": "route-sweep"}'
    async with session_for_tenant(tenant["tenant_id"]) as db:
        connection = await db.get(MdmConnection, tenant["connection_id"])
        stored = None if connection.credentials_encrypted == secret else connection.credentials_encrypted
        stored, connection.credentials_encrypted = (stored, connection.updated_at), secret
        device = await db.get(Device, tenant["device_id"])
        subject = {"mdm_connection_id": device.mdm_connection_id, "subject_kind": "computer", "subject_id": device.external_id}
        span = (await db.execute(select(ObservationSpan).filter_by(**subject, is_current=True))).scalars().first()
        if span is None:
            times = dict.fromkeys(("first_observed_at", "last_observed_at", "first_collected_at", "last_collected_at"), now)
            empty = digest("route-sweep", "{}")
            span = ObservationSpan(**subject, **times, contract_version="v0", aperture_digest=empty, head_digest=empty)
            span.section_digests, span.last_trigger, span.serial_number = {}, "sweep", device.serial_number
            span.label = "route sweep"  # how `_tidy` knows the span is ours: the one found above may be another file's
            db.add(span)
            await db.flush()
        change = (await db.execute(select(DeviceChange).filter_by(span_id=span.id))).scalars().first()
        if change is None:
            at = {"observed_at": now, "collected_at": now, "trigger": "sweep", "policy_version": "v0"}
            change = DeviceChange(**subject, **at, span_id=span.id, section="applications", change="added", level="normal")
            change.serial_number, change.entry_label = device.serial_number, "route sweep"
            db.add(change)
            await db.flush()
        snapshot = await build_snapshot(db, BuildPlan(appHashes=["0" * 32]), f"route sweep {tenant['tenant_id']}")
        plan = ApplicationPatchPlan(title="route sweep patch plan", created_by="route sweep", snapshot=snapshot)
        db.add(plan)
        passkey = _passkey(tenant["account_id"], "route sweep")
        db.add(passkey)
        await db.commit()
        return {
            "span_id": span.id,
            "change_id": change.id,
            "subject": device.external_id,
            "stored": stored,
            "plan_id": plan.id,
            "passkey_id": passkey.id,
            "order_id": await _order(tenant),
        }


def _passkey(account_id: str, name: str):
    """A passkey row on the admin's account (#955), whose path id `DELETE /api/auth/passkeys/{passkey_id}` names: never
    signed with, so no key behind it is needed."""
    from app.core.passkeys import PROVIDER, subject_for
    from app.models.schema import AuthIdentity

    credential = os.urandom(32)
    return AuthIdentity(
        account_id=account_id,
        provider=PROVIDER,
        subject=subject_for(credential),
        credential_id=credential,
        public_key=b"\xa0",
        sign_count=0,
        rp_id="sweep.example",
        name=name,
    )


async def _tidy(rows: dict[str, dict], since: datetime) -> None:
    """What the sweep and `_seed` made, gone, and the connections' stored credential put back; the second
    tenant's change policy and history slots go too (tests/test_tenancy_sweep.py asserts that tenant holds no
    change policy). Run before the sweep as well, so a run cut short leaves nothing the next one meets."""
    from app.core.database import session_for_tenant
    from app.models import schema as s
    from tests.agent.test_agent_orders_db import QUESTION

    for tenant in rows.values():
        async with session_for_tenant(tenant["tenant_id"]) as db:
            # Every order of the tenant's admin, and each one's run: an order the own lane deleted leaves its run
            # behind. By account and not by `_order`'s label, so an order a failed run kept through the route goes too
            # and the next run's keeps meet no limit.
            await db.execute(delete(s.AgentOrder).where(s.AgentOrder.account_id == tenant["account_id"]))
            asked = s.AgentRun.account_id == tenant["account_id"], s.AgentRun.question == QUESTION
            await db.execute(delete(s.AgentRun).where(*asked))
            await db.execute(delete(s.ApplicationPatchPlan).where(s.ApplicationPatchPlan.title.like("route sweep%")))
            swept = s.AuthIdentity.provider == "webauthn", s.AuthIdentity.name.like("route sweep%")
            await db.execute(delete(s.AuthIdentity).where(*swept))
            mine = s.UserSession.account_id == tenant["account_id"], s.UserSession.created_at >= since
            await db.execute(delete(s.UserSession).where(*mine))
            # The own lane's sign-in counts against the operational tenant, as a failed one.
            await db.execute(delete(s.LoginAttempt).where(s.LoginAttempt.identifier == ADMIN2[0]))
            await db.execute(delete(s.DeviceChange).where(s.DeviceChange.entry_label == "route sweep"))
            await db.execute(delete(s.ObservationSpan).where(s.ObservationSpan.label == "route sweep"))
            if "stored" in tenant:
                connection = await db.get(s.MdmConnection, tenant["connection_id"])
                connection.credentials_encrypted, connection.updated_at = tenant["stored"]
            await db.commit()
    async with session_for_tenant(rows["t2"]["tenant_id"]) as db:
        accounts = select(s.Account.id).where(s.Account.email.like("route-sweep%@sweep.example.com"))
        for model in (s.UserSession, s.ApiToken, s.AuthIdentity, s.AccountRole):
            await db.execute(delete(model).where(model.account_id.in_(accounts)))
        await db.execute(delete(s.Account).where(s.Account.id.in_(accounts)))
        totp = s.AuthIdentity.account_id == rows["t2"]["account_id"], s.AuthIdentity.provider == "totp"
        await db.execute(delete(s.AuthIdentity).where(*totp))
        destinations = select(s.Destination.id).where(s.Destination.name.like("route sweep%"))
        await db.execute(delete(s.OutboxDelivery).where(s.OutboxDelivery.destination_id.in_(destinations)))
        named = ((s.Destination, "name"), (s.ApiToken, "name"), (s.SubmissionCase, "app_name"), (s.AppPromotion, "app_name"))
        for model, column in named:
            await db.execute(delete(model).where(getattr(model, column).like("route sweep%")))
        await db.execute(delete(s.Run).where(s.Run.started_at >= since))
        await db.execute(delete(s.Collection).where(s.Collection.name.like("route sweep%")))
        connections = select(s.MdmConnection.id).where(s.MdmConnection.name.like("route sweep%"))
        await db.execute(delete(s.MdmSyncState).where(s.MdmSyncState.mdm_connection_id.in_(connections)))
        await db.execute(delete(s.MdmConnection).where(s.MdmConnection.id.in_(connections)))
        await db.execute(delete(s.EventOutbox).where(s.EventOutbox.created_at >= since))
        await db.execute(delete(s.PostureSnapshot).where(s.PostureSnapshot.captured_at >= since))
        await db.execute(delete(s.ChangePolicy))
        await db.execute(delete(s.DeviceHistoryPreference))
        await db.commit()


@pytest_asyncio.fixture(scope="module", loop_scope="session")
async def tenants():
    """The tenancy sweep's two tenants and rows, with what `_seed` adds, tidied either side."""
    rows = await two_tenant_rows(outbox_events=False)
    await _tidy(rows, datetime.now(UTC))
    started = datetime.now(UTC)
    for tenant in rows.values():
        tenant |= await _seed(tenant)
    yield rows
    await _tidy(rows, started)


@asynccontextmanager
async def _client(tenant: dict | None):
    """Use the seeded admin's passkey so the sweep reaches credential handlers, or sign out for None."""
    from app.core import passkeys
    from app.core.auth import create_session
    from app.core.database import session_for_tenant
    from app.models.schema import Account

    cookies, headers = {}, {}
    if tenant is not None:
        async with session_for_tenant(tenant["tenant_id"]) as db:
            session, raw = await create_session(
                db,
                await db.get(Account, tenant["account_id"]),
                identity_id=None,
                auth_method=passkeys.METHOD,
                factor_verified_at=datetime.now(UTC),
            )
            cookies, headers = {"loon_session": raw}, {"X-CSRF-Token": session.csrf_token}
            await db.commit()
    # The status a client sees, a crash included: the app's own "request failed" log line carries the traceback.
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="https://sweep.example", cookies=cookies, headers=headers) as c:
        yield c


def _values(tenant: dict) -> dict[str, object]:
    """Each parameter's value as `tenant`: its rows' ids, under every name a route gives them."""
    spelt = {name: template.format(**tenant) for name, (_, template) in ALIASES.items()}
    return {**SHARED, **{name: tenant[name] for name in OWNED}, **spelt}


async def _send(client: httpx.AsyncClient, method: str, path: str, route: APIRoute, values: dict, also=()) -> httpx.Response:
    """The request `values` names: every required parameter, and an optional one only when `also` names it."""
    sent = [(where, wire, values[name]) for where, name, wire, required in _params(path, route) if required or name in also]
    url = re.sub(r"{(\w+)(?::\w+)?}", lambda m: str(values[m[1]]), path)
    query = {wire: value for where, wire, value in sent if where == "query"}
    ids = {wire: value for where, wire, value in sent if where == "body"}
    needs_body = route.body_field is not None and route.body_field.field_info.is_required()
    body = BODIES.get(f"{method} {path}", {} if needs_body else None)
    if path == "/api/explain":
        body = {"kind": "change", "subject": {"changeId": values["change_id"]}}
    body = jsonable_encoder({**(body or {}), **ids}) if ids else body
    headers = {"X-Expected-Tenant-ID": str(values["tenant_id"])} if method != "GET" and path.startswith("/api/mcp/") else {}
    return await client.request(method, url, params=query, json=body, headers=headers)


def _said(method: str, path: str, response: httpx.Response) -> str:
    return f"{method} {path} answered {response.status_code}: {response.text[:400]}"


def _no_5xx(method: str, path: str, response: httpx.Response) -> None:
    if response.status_code == 500 and response.text == "Internal Server Error":
        raise Crash(_said(method, path, response))
    assert response.status_code < 500, _said(method, path, response)


def _handled(method: str, path: str, response: httpx.Response) -> None:
    """Never a 5xx, and the request reached its handler: neither the gate's refusal nor FastAPI's own 422,
    whose list of fields means this file's body or value is wrong, and which would make any lane vacuous."""
    _no_5xx(method, path, response)
    answer = response.json() if response.content and response.headers.get("content-type") == "application/json" else None
    detail = answer.get("detail") if isinstance(answer, dict) else None
    unreached = detail in GATE if isinstance(detail, str) else response.status_code == 422
    assert not unreached, f"the request never reached its handler; fix this file's body or value: {_said(method, path, response)}"


# --- 1. Signed out: 401 or 404 -----------------------------------------------------------


@pytest.mark.parametrize(("method", "path", "route"), _cases("signed-out", [r for r in ROUTES if not _public(r[1])]))
async def test_a_signed_out_caller_gets_401_or_404(tenants, method, path, route) -> None:
    async with _client(None) as client:
        response = await _send(client, method, path, route, _values(tenants["t1"]))
    _no_5xx(method, path, response)
    assert response.status_code in (401, 404), _said(method, path, response)


# --- 2. The other tenant: its ids answer as ids nobody holds, nothing of it moves, no read carries it --


def _absent(value: object) -> object:
    if isinstance(value, uuidlib.UUID):
        return uuidlib.UUID(int=0xDEAD)
    return 2_147_483_647 if isinstance(value, int) else "route-sweep-absent"


async def _held(tenant: dict, key: str) -> dict[str, list[str]]:
    """The row `key` names in `tenant`, and every row pointing at it, read in that tenant's session: not
    through the tenant_id every row carries, which from the tenant's own row would read all of it."""
    from app.core.database import Base, session_for_tenant
    from app.models import schema

    table = getattr(schema, OWNED[key]).__table__
    columns = [table.c.id] + [
        fk.parent
        for t in Base.metadata.sorted_tables
        for fk in t.foreign_keys
        if fk.column is table.c.id and fk.parent.name != "tenant_id"
    ]
    held: dict[str, list[str]] = {}
    async with session_for_tenant(tenant["tenant_id"]) as db:
        for column in columns:
            rows = (await db.execute(select(column.table).where(column == tenant[key]))).all()
            assert rows or column is not table.c.id, f"the fixture holds no {table.name} row {tenant[key]}"
            held[f"{column.table.name}.{column.name}"] = sorted(map(repr, rows))
    return held


CROSS = [(m, p, r, probe) for m, p, r in ROUTES if not _public(p) for probe in _probes(p, r)]
DIRECTIONS = pytest.mark.parametrize(("actor", "owner"), [("t1", "t2"), ("t2", "t1")], ids=["t1-asks-t2", "t2-asks-t1"])


@DIRECTIONS
@pytest.mark.parametrize(("method", "path", "route", "probe"), _cases("cross-tenant", CROSS))
async def test_another_tenants_id_answers_as_an_absent_one(tenants, method, path, route, probe, actor, owner) -> None:
    where, name, _, required = probe
    mine, key = _values(tenants[actor]), ALIASES.get(name, (name,))[0]
    theirs = mine | {name: _values(tenants[owner])[name]}
    nobody = mine | {name: _values({k: _absent(v) for k, v in tenants[owner].items()})[name]}
    before = await _held(tenants[owner], key)
    async with _client(tenants[actor]) as client:
        foreign = await _send(client, method, path, route, theirs, {name})
        absent = await _send(client, method, path, route, nobody, {name})
    for response in (foreign, absent):
        _handled(method, path, response)
    if where != "body" and required:
        assert foreign.status_code == 404, _said(method, path, foreign)
    said = f"{_said(method, path, foreign)}; for an id nobody holds, {absent.status_code}: {absent.text[:400]}"
    assert (foreign.status_code, foreign.content) == (absent.status_code, absent.content), said
    assert await _held(tenants[owner], key) == before, f"{method} {path} changed the other tenant's rows"


def _marks(tenants: dict, label: str) -> list[str]:
    """Strings only `label`'s tenant holds: the seed's names for its rows, and each of its ids that is not a
    small integer, which any answer could carry (a connection's, a device's, a destination's, a collection's)."""
    tenant, email = tenants[label], {"t1": ADMIN1, "t2": ADMIN2}[label][0]
    names = [f"com.{label}.app", f"{label}SERIAL", f"{label}-host", f"{label}-device-1", f"{label} jamf", f"{label}.jamfcloud"]
    names += [f"{label} token", f"{label} Sweep App", f"{label} sweep run", email, tenant["destination_name"]]
    names += [f"{label} Sweep Promotion", f"com.{label}.promoted"]
    owned = ("tenant_id", "account_id", "token_id", "job_id", "case_id", "promotion_id", "span_id")
    return [*names, *(str(tenant[key]) for key in owned)]


@DIRECTIONS
@pytest.mark.parametrize(("method", "path", "route"), _cases("reads", [r for r in ROUTES if r[0] == "GET" and not _public(r[1])]))
async def test_no_read_carries_the_other_tenants_rows(tenants, method, path, route, actor, owner) -> None:
    async with _client(tenants[actor]) as client:
        response = await _send(client, method, path, route, _values(tenants[actor]))
    _handled(method, path, response)
    seen = [mark for mark in _marks(tenants, owner) if mark in response.text]
    assert not seen, f"{method} {path} answered {actor} with {owner}'s {seen}"


# --- 3. A tenant's own ids: never a 5xx -----------------------------------------------------


async def _doomed(tenant: dict, name: str) -> object:
    """A row of `name`'s kind made for the write its path names, so no write changes a row another lane reads."""
    from app.core.bootstrap import create_account
    from app.core.content_keys import app_title_key
    from app.core.database import session_for_tenant
    from app.core.submissions import mint_case_key
    from app.models.schema import (
        ApiToken,
        ApiTokenTenant,
        ApplicationPatchPlan,
        AppPromotion,
        Collection,
        Destination,
        MdmConnection,
        SubmissionCase,
    )

    tag = uuidlib.uuid4().hex[:8]
    label = f"route sweep {tag}"
    made = {
        "case_id": lambda: SubmissionCase(
            kind="coverage", app_name=label, platform="macos", versions=["1.0"], case_key=mint_case_key()
        ),
        "collection_id": lambda: Collection(
            mdm_connection_id=tenant["connection_id"], name=label, kind="catalog", frequency="hourly", timezone="UTC"
        ),
        "promotion_id": lambda: AppPromotion(
            key_title=app_title_key(label, f"com.sweep.{tag}"), app_name=label, bundle_id=f"com.sweep.{tag}"
        ),
        "connection_id": lambda: MdmConnection(name=label, provider="jamf", base_url="https://doomed.jamfcloud.com"),
        "destination_id": lambda: Destination(name=label, type="generic_webhook", url="https://doomed.example", auth_type="none"),
        "token_id": lambda: ApiToken(id=f"sweep{tag}", account_id=tenant["account_id"], name=label, token_hash=tag * 8),
        "passkey_id": lambda: _passkey(tenant["account_id"], label),
    }
    if name == "plan_id":
        async with session_for_tenant(tenant["tenant_id"]) as db:
            original = await db.get(ApplicationPatchPlan, tenant["plan_id"])
            row = ApplicationPatchPlan(title=label, created_by=label, snapshot=original.snapshot)
            db.add(row)
            await db.commit()
            return row.id
    if name == "order_id":
        return await _order(tenant)
    if name not in made and name != "account_id":
        return tenant[name]
    async with session_for_tenant(tenant["tenant_id"]) as db:
        if name == "account_id":
            row, _ = await create_account(db, email=f"route-sweep-{tag}@sweep.example.com", display_name=label, password=PASSWORD)
        else:
            row = made[name]()
            db.add(row)
            if name == "token_id":
                db.add(ApiTokenTenant(token_hash=row.token_hash, tenant_id=tenant["tenant_id"]))
        await db.commit()
        return row.id


async def _fingerprint(tenant: dict) -> dict[str, str | None]:
    """A digest per table of the rows `tenant` holds, its `tenants` row included, read in its own session; all
    but the own lane's failed sign-in, which lands in the operational tenant, as every unbound sign-in does."""
    from app.core.database import Base, session_for_tenant

    where = {t.name: "tenant_id = :tenant" for t in Base.metadata.sorted_tables if "tenant_id" in t.c}
    where |= {"tenants": "id = :tenant", "login_attempts": f"tenant_id = :tenant AND identifier <> '{ADMIN2[0]}'"}
    # A passkey sign-in's challenge, which the own lane's public request asks for, lands there too (#955).
    where["passkey_challenges"] = "tenant_id = :tenant AND purpose <> 'sign-in'"
    sql = "SELECT md5(string_agg(r::text, ',' ORDER BY r::text)) FROM {} r WHERE {}"
    async with session_for_tenant(tenant["tenant_id"]) as db:
        return {name: await db.scalar(text(sql.format(name, w)), {"tenant": tenant["tenant_id"]}) for name, w in where.items()}


@pytest_asyncio.fixture(scope="module", loop_scope="session")
async def untouched(tenants):
    """Every row the operational tenant holds, before the own lane writes as the second tenant."""
    return await _fingerprint(tenants["t1"])


@pytest.mark.usefixtures("untouched")
@pytest.mark.parametrize(("method", "path", "route"), _cases("own", ROUTES))
async def test_a_tenant_never_gets_a_5xx_for_its_own_ids(tenants, method, path, route) -> None:
    mine = tenants["t2"]
    values = _values(mine)
    if method != "GET":
        values |= {name: await _doomed(mine, name) for where, name, _, _ in _probes(path, route) if where == "path"}
    async with _client(mine) as client:
        response = await _send(client, method, path, route, values, {name for _, name, _, _ in _params(path, route)})
    _handled(method, path, response)
    refused, listed = response.status_code >= 400, f"{method} {path}" in STOPPED
    assert refused == listed, f"{_said(method, path, response)}: {'listed in' if listed else 'not in'} STOPS"


async def test_the_own_lane_moved_nothing_the_other_tenant_holds(tenants, untouched) -> None:
    """The own lane's writes include settings named by a key every tenant shares (a flag, a provider, a title)
    or by none (a policy), which no id names for the cross-tenant lane to ask. Runs after it, by file order."""
    now = await _fingerprint(tenants["t1"])
    assert now == untouched, f"the own lane changed the operational tenant's {sorted(k for k in now if now[k] != untouched[k])}"


async def test_chartability_is_a_scoped_durable_admin_decision(tenants):
    from app.core.bootstrap import create_account
    from app.core.database import session_for_tenant
    from app.mdm.jamf.contract import canonicalize_extension_attribute_definition
    from app.models.schema import ChangePolicy, MdmConnection
    from app.observations.ledger import record_observation

    mine, other = tenants["t1"], tenants["t2"]
    subject = uuidlib.uuid4().hex
    base = "/api/attributes/ea"
    cid = mine["connection_id"]
    path = f"{base}/{cid}/{subject}/chartability"
    key = f"ea:{cid}:{subject}"
    async with session_for_tenant(mine["tenant_id"]) as db:
        second = MdmConnection(name=subject, provider="jamf", base_url="https://example.invalid")
        db.add(second)
        reader, _ = await create_account(
            db, email=f"{subject}@example.invalid", display_name="Reader", password=PASSWORD, roles=("viewer",)
        )
        await db.flush()
        for connection in (cid, second.id):
            observation = canonicalize_extension_attribute_definition({"id": subject, "name": "Fixture", "dataType": "STRING"})
            await record_observation(
                db, connection_id=connection, observation=observation, aperture_digest=subject, trigger="sweep"
            )
        await db.commit()
    async with _client(mine | {"account_id": reader.id}) as client:
        facts = await client.get(f"/api/attributes/{key}")
        assert facts.status_code == 200 and facts.json()["label"] == "Fixture" and facts.json()["inputType"] is None
        assert (await client.put(path, json={"chartable": True})).status_code == 403
    async with _client(other) as client:
        assert (await client.get(f"/api/attributes/{key}")).status_code == 404
        assert (await client.put(path, json={"chartable": True})).status_code == 404
    async with _client(mine) as client:

        async def flags():
            return {entry["key"]: entry["chartable"] for entry in (await client.get("/api/attributes")).json()}

        assert not (await flags())[key]
        for decision in (True, False):
            assert (await client.put(path, json={"chartable": decision})).json() == {"chartable": decision}
            assert (await client.put("/api/changes/policy", json={})).is_success
            saved = await flags()
            assert saved[key] is decision and not saved[f"ea:{second.id}:{subject}"]
    async with session_for_tenant(mine["tenant_id"]) as db:
        assert (await db.scalar(select(ChangePolicy.overrides)))[key] is False
