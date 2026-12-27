"""An agent run's grant against Postgres (#1169), row-level security on, in two organizations.

A real person signs in, a run starts from their session, and its reads go through the real
dispatcher and the API's own sign-in: what the run may read and where, each way its session or
its account's standing ends and what the run's next read is then answered, that its reads are not
its person's activity, the audit records, and that a grant beside another credential is refused.

Each test has accounts of its own, removed afterwards, so a password one test changes is not the
next one's. A run's id is the test's own (`tests/test_run_grant.py` says why). The route that
will start a run does not exist yet: these tests start one the way it will, from the principal
the sign-in makes for the asking session. Gated on RUN_DB_TESTS.
"""

from __future__ import annotations

import asyncio
import logging
import os
import secrets
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx
import pyotp
import pytest
import pytest_asyncio
from fastapi import Request, Response
from mcp.types import LATEST_PROTOCOL_VERSION
from sqlalchemy import delete, select, update

from app.agent.bridge import AGENT_TOOLS
from app.core import auth, run_grant
from app.core.auth import MCP_DISPATCH_MARKER, MFA_ENROLMENT_REQUIRED, Principal
from app.core.database import session_for_tenant, unscoped_session
from app.core.logging import ContextFilter
from app.core.permissions import Permission
from app.core.run_grant import RUN_GRANT_KEY, RunGrant, RunRefused
from app.core.tenancy import IDENTITY_RESOLUTION_TENANT_ID, OPERATIONAL_TENANT_ID
from app.main import app
from app.mcp.access import resolve_grant
from app.mcp.dispatch import APIError, Dispatcher
from app.mcp.tools import TOOLS
from app.models.schema import (
    Account,
    AccountRole,
    AccountTenant,
    ApiToken,
    ApiTokenTenant,
    AuthIdentity,
    LoginAttempt,
    MdmConnection,
    PasskeyChallenge,
    SessionTenant,
    Tenant,
    UserSession,
)
from tests.agent import seed
from tests.agent.test_agent_bridge_db import made_up  # noqa: F401
from tests.soft_passkey import SoftPasskey
from tests.test_run_grant import ASKER, MARKER_KEY, answered, carrying, no_run_left_live, offers, refusals  # noqa: F401

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]
PASSWORD, NEW = "run-grant-the-first-password", "run-grant-the-next-password"
ORIGIN = "https://run-grant.example.com"
VIEWER_READS = frozenset({Permission.DEVICE_READ, Permission.APP_READ, Permission.VULN_READ})
SIGNED_OUT = {"detail": "Not authenticated"}
# Listed routes that ask for a permission a viewer does not hold: connection, destination, audit and system.
REFUSED_A_VIEWER = ["/api/mdm/connections", "/api/outbox", "/api/posture/registry", "/api/runs", "/api/system/update-status"]


def client() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN)


async def sign_in(browser: httpx.AsyncClient, email: str, password: str = PASSWORD) -> httpx.AsyncClient:
    answer = await browser.post("/api/auth/login", json={"email": email, "password": password})
    assert answer.status_code == 200, answer.text
    browser.headers["X-CSRF-Token"] = browser.cookies.get("loon_csrf", "")
    return browser


async def set_policy(word: str, tenant_id: uuid.UUID = OPERATIONAL_TENANT_ID) -> None:
    async with session_for_tenant(tenant_id) as db:
        await db.execute(update(Tenant).where(Tenant.id == tenant_id).values(mfa_required=word))
        await db.commit()


@pytest_asyncio.fixture(loop_scope="session")
async def people(tenant_ready):
    """The person who asks (an administrator), a viewer, and a second administrator who acts on
    them: this test's own, with every row they leave removed afterwards and the policy off."""
    from app.core.bootstrap import create_account

    tag = uuid.uuid4().hex[:10]
    emails = {who: f"run-grant-{who}-{tag}@example.com" for who in ("asker", "viewer", "admin")}
    made = {}
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        for who, email in emails.items():
            role = "viewer" if who == "viewer" else "admin"
            made[who], _ = await create_account(db, email=email, display_name=email, password=PASSWORD, roles=(role,))
        await db.commit()
    ids = [account.id for account in made.values()]
    try:
        yield SimpleNamespace(**emails, **{f"{who}_id": account.id for who, account in made.items()})
    finally:
        await set_policy("off")
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
            await db.execute(delete(PasskeyChallenge).where(PasskeyChallenge.account_id.in_(ids)))
            for model in (UserSession, ApiToken, AccountTenant, AuthIdentity, AccountRole):
                await db.execute(delete(model).where(model.account_id.in_(ids)))
            await db.execute(delete(Account).where(Account.id.in_(ids)))
            await db.execute(delete(LoginAttempt).where(LoginAttempt.identifier.in_(list(emails.values()))))
            await db.commit()


@pytest_asyncio.fixture(loop_scope="session")
async def second(people):
    """A second organization with one connection of its own, and the asker's membership in it as
    an administrator. Every row removed afterwards, the organization last."""
    tenant_id = uuid.uuid4()
    async with unscoped_session() as db:
        db.add(Tenant(id=tenant_id, slug=f"run-grant-{tenant_id.hex[:8]}", name="Run grant's second", kind="operational"))
        await db.commit()
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        db.add(AccountTenant(account_id=people.asker_id, tenant_id=tenant_id, roles=["admin"]))
        await db.commit()
    async with session_for_tenant(tenant_id) as db:
        db.add(MdmConnection(name="the second's jamf", provider="jamf", base_url="https://second.example.com", is_active=False))
        await db.commit()
    try:
        yield tenant_id
    finally:
        async with session_for_tenant(tenant_id) as db:
            await db.execute(delete(MdmConnection))
            await db.commit()
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
            # Sessions switched into it live at home; their index rows name it.
            hashes = select(SessionTenant.token_hash).where(SessionTenant.tenant_id == tenant_id)
            await db.execute(delete(UserSession).where(UserSession.token_hash.in_(hashes)))
            await db.execute(delete(AccountTenant).where(AccountTenant.tenant_id == tenant_id))
            await db.commit()
        async with unscoped_session() as db:
            await db.execute(delete(Tenant).where(Tenant.id == tenant_id))
            await db.commit()


async def _through_the_gate(headers: list[tuple[bytes, bytes]]) -> Principal:
    scope = {"type": "http", "method": "GET", "path": "/api/auth/me", "root_path": "", "query_string": b"", "headers": headers}
    request = Request({**scope, "state": {}})
    async with session_for_tenant(IDENTITY_RESOLUTION_TENANT_ID) as db:
        await auth.authenticate(request, Response(), db)
    return request.state.principal


async def asking(browser: httpx.AsyncClient | None = None, *, bearer: str | None = None) -> Principal:
    """The principal the sign-in makes for a request from this browser's session, or with this
    token: what the route that starts a run will be handed. Made in a task of its own, so the
    organization and actor the sign-in sets stay out of the test's."""
    header = (b"authorization", f"Bearer {bearer}".encode()) if bearer else None
    header = header or (b"cookie", f"loon_session={browser.cookies.get('loon_session')}".encode())
    return await asyncio.create_task(_through_the_gate([header]))


@asynccontextmanager
async def a_run(browser: httpx.AsyncClient):
    """A run started from this browser's session, for as long as the block lasts."""
    principal = await asking(browser)
    with run_grant.acting_for(principal, uuid.uuid4()) as grant:
        yield grant


@pytest_asyncio.fixture(loop_scope="session")
async def read():
    """One read as a run, through the real dispatcher and sign-in: what the API answered, or the
    status it refused with."""
    dispatcher = Dispatcher(app)

    async def as_run(grant: RunGrant, path: str, **params):
        try:
            return await dispatcher.read(ASKER, grant, "GET", path, params=params or None)
        except APIError as refused:
            return refused.status

    yield as_run
    await dispatcher.close()


def trail(tenant_id: uuid.UUID, action: str, run: RunGrant | None = None) -> list[dict]:
    """The organization's audit records of one action, as written to disk; with `run`, those that name it."""
    import json

    from app.core.audit import audit_path_for

    path = audit_path_for(str(tenant_id))
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path.exists() else []
    named = str(run.run_id) if run is not None else None
    return [row for row in rows if row["action"] == action and named in (None, row["actor_id"], row["target_id"])]


async def session_row(session_id: str) -> UserSession | None:
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        return await db.get(UserSession, session_id)


async def change(statement) -> None:
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        await db.execute(statement)
        await db.commit()


async def minted(account_id: str, scopes: list[str], *, name: str = "run grant test") -> str:
    """A token of this account's, made as `tests/agent/seed.py` makes one. The raw value is returned and kept nowhere."""
    from app.core.security import hash_token
    from app.core.tokens import generate_token

    token = generate_token()
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        db.add(
            ApiToken(
                id=token.token_id,
                account_id=account_id,
                name=name,
                token_hash=hash_token(token.secret),
                scopes=scopes,
                expires_at=datetime.now(UTC) + timedelta(days=1),
            )
        )
        await db.flush()
        db.add(ApiTokenTenant(token_hash=hash_token(token.secret), tenant_id=OPERATIONAL_TENANT_ID))
        await db.commit()
    return token.raw


def ended(grant: RunGrant, caplog, reason: str) -> bool:
    """The last read was refused for `reason`, and that ended the run for good."""
    return refusals(caplog)[-1:] == [(reason, True)] and run_grant.live(grant) is None


# --- what a run reads, and where --------------------------------------------------------------


async def test_a_run_reads_what_its_person_may_and_no_more(people, read, caplog) -> None:
    caplog.set_level(logging.WARNING, logger="app.core.auth")
    async with client() as viewer, client() as asker:
        await sign_in(viewer, people.viewer)
        await sign_in(asker, people.asker)
        async with a_run(viewer) as theirs, a_run(asker) as mine:
            assert theirs.permissions == VIEWER_READS and mine.permissions == run_grant.RUN_PERMISSIONS
            assert (theirs.account_id, theirs.email) == (people.viewer_id, people.viewer)
            assert theirs.home_tenant_id == theirs.acting_tenant_id == OPERATIONAL_TENANT_ID

            assert isinstance(await read(theirs, "/api/devices", pageSize=1), dict)
            assert isinstance(await read(theirs, "/api/system/version"), dict), "the one listed route that names no permission"
            for path in REFUSED_A_VIEWER:
                assert await read(theirs, path) == 403, path
            assert isinstance(await read(theirs, "/api/alerts"), dict)
            assert run_grant.live(theirs) is theirs, "a missing permission refuses the read and the run goes on"
            assert isinstance(await read(mine, "/api/mdm/connections"), list)
            assert isinstance(await read(mine, "/api/outbox"), dict | list)

            # A role gained after the run began adds nothing to it: it holds what its person held then.
            await change(update(AccountRole).where(AccountRole.account_id == people.viewer_id).values(role="admin"))
            assert await read(theirs, "/api/mdm/connections") == 403
            assert (await viewer.get("/api/mdm/connections")).status_code == 200, "their own session does hold it now"
    assert refusals(caplog) == [], "none of these was a refusal of the run itself"

    # Each refusal is in the trail under the run's own actor, with the asking request's id and address.
    denied = trail(OPERATIONAL_TENANT_ID, "authz.denied", theirs)
    assert [row["target_id"] for row in denied] == [*REFUSED_A_VIEWER, "/api/mdm/connections"]
    for row in denied:
        assert (row["actor_type"], row["actor_id"]) == ("agent_run", str(theirs.run_id))
        assert row["actor_label"] == f"{people.viewer} via agent run {theirs.run_id}"
        assert (row["request_id"], row["ip"], row["user_agent"]) == ("asked-1169", "127.0.0.1", "run-grant-test")
    assert denied[0]["metadata"] == {"method": "GET", "missing_permissions": ["connection:read"]}


async def test_a_run_reads_the_organization_it_was_asked_in_and_never_another(people, second, read, caplog) -> None:
    caplog.set_level(logging.WARNING, logger="app.core.auth")
    async with client() as asker:
        await sign_in(asker, people.asker)
        async with a_run(asker) as at_home:
            names = [row["name"] for row in await read(at_home, "/api/mdm/connections")]
            assert "the second's jamf" not in names

            switched = await asker.post("/api/auth/switch-tenant", json={"tenantId": str(second)})
            assert switched.status_code == 200, switched.text
            asker.headers["X-CSRF-Token"] = asker.cookies.get("loon_csrf", "")
            # The switch ended the session that asked, so it ended the run that session started.
            assert await read(at_home, "/api/mdm/connections") == 401 and ended(at_home, caplog, "session_ended")

        async with a_run(asker) as there:
            assert (there.home_tenant_id, there.acting_tenant_id) == (OPERATIONAL_TENANT_ID, second)
            assert [row["name"] for row in await read(there, "/api/mdm/connections")] == ["the second's jamf"]
            assert trail(second, "agent.run.started", there) and not trail(OPERATIONAL_TENANT_ID, "agent.run.started", there)

            # Its roles are the membership's there, read at each call, and the home roles never stand in.
            await change(update(AccountTenant).where(AccountTenant.tenant_id == second).values(roles=["viewer"]))
            assert await read(there, "/api/mdm/connections") == 403
            assert isinstance(await read(there, "/api/devices", pageSize=1), dict)
            (denied,) = trail(second, "authz.denied", there)
            assert (denied["tenant_id"], denied["actor_type"]) == (str(second), "agent_run")

            await change(delete(AccountTenant).where(AccountTenant.tenant_id == second))
            assert await read(there, "/api/devices", pageSize=1) == 401 and ended(there, caplog, "membership")
            # Given back a moment later, it does not bring the run back.
            await change(AccountTenant.__table__.insert().values(account_id=people.asker_id, tenant_id=second, roles=["admin"]))
            assert await read(there, "/api/devices", pageSize=1) == 401 and refusals(caplog)[-1] == ("not_live", False)


async def test_each_listed_tool_reads_through_a_runs_grant_what_it_reads_through_a_token(
    made_up,  # noqa: F811
    people,
    read,
    monkeypatch,
) -> None:
    """The 22 tools over the made-up fleet, by a person who switched into that organization as an
    administrator: each answer is the one the same tool gets with the fleet's read token. The clock
    behind `get_delivery_status` is stopped, because it gives an age in whole seconds and a second
    can end between the two reads."""
    at = datetime.now(UTC)

    class Clock:
        @staticmethod
        def now(tz):
            return at

    monkeypatch.setattr("app.api.outbox.datetime", Clock)
    await change(AccountTenant.__table__.insert().values(account_id=people.asker_id, tenant_id=seed.TENANT_ID, roles=["admin"]))
    async with client() as asker:
        await sign_in(asker, people.asker)
        assert (await asker.post("/api/auth/switch-tenant", json={"tenantId": str(seed.TENANT_ID)})).status_code == 200
        async with a_run(asker) as grant:
            assert (grant.home_tenant_id, grant.acting_tenant_id) == (OPERATIONAL_TENANT_ID, seed.TENANT_ID)

            async def request(method, path, *, params=None, json=None):
                assert (method, json) == ("GET", None)
                answer = await read(grant, path, **(params or {}))
                assert not isinstance(answer, int), f"{path} was refused: {answer}"
                return answer

            for name in AGENT_TOOLS:
                arguments = made_up.arguments.get(name, {})
                as_token = await made_up.read.call(name, **arguments)
                assert await TOOLS[name].execute(dict(arguments), request) == as_token, name


# --- the person's standing, read at every call ------------------------------------------------


async def test_a_role_taken_away_takes_its_reads_from_the_runs_next_call(people, read, caplog) -> None:
    caplog.set_level(logging.WARNING, logger="app.core.auth")
    async with client() as asker, client() as admin:
        await sign_in(asker, people.asker)
        await sign_in(admin, people.admin)
        async with a_run(asker) as grant:
            assert isinstance(await read(grant, "/api/mdm/connections"), list)
            demoted = await admin.patch(f"/api/accounts/{people.asker_id}", json={"roles": ["viewer"]})
            assert demoted.status_code == 200, demoted.text
            assert await read(grant, "/api/mdm/connections") == 403
            assert isinstance(await read(grant, "/api/devices", pageSize=1), dict) and run_grant.live(grant) is grant
            # Given back while the run lasts, the run reads it again: it is cut to what its person holds now.
            assert (await admin.patch(f"/api/accounts/{people.asker_id}", json={"roles": ["admin"]})).status_code == 200
            assert isinstance(await read(grant, "/api/mdm/connections"), list)

            # Every role gone: refused on the route that names no permission, and the run is over.
            await change(delete(AccountRole).where(AccountRole.account_id == people.asker_id))
            assert await read(grant, "/api/system/version") == 401 and ended(grant, caplog, "no_permissions")
            assert (await asker.get("/api/system/version")).status_code == 200, "the session itself is still signed in"


@pytest.mark.parametrize("how", ["change", "reset", "disable"])
async def test_a_password_change_a_reset_and_a_disable_each_end_the_run_at_its_next_call(people, read, caplog, how) -> None:
    caplog.set_level(logging.WARNING, logger="app.core.auth")
    async with client() as asker, client() as admin:
        await sign_in(asker, people.asker)
        await sign_in(admin, people.admin)
        async with a_run(asker) as grant:
            assert isinstance(await read(grant, "/api/system/version"), dict)
            if how == "change":
                done = await asker.post("/api/auth/change-password", json={"currentPassword": PASSWORD, "newPassword": NEW})
                # The person's own session is carried forward and goes on. The run does not.
                assert done.status_code == 204 and (await asker.get("/api/auth/me")).status_code == 200
            elif how == "reset":
                done = await admin.post(f"/api/accounts/{people.asker_id}/reset-password", json={"newPassword": NEW})
            else:
                done = await admin.patch(f"/api/accounts/{people.asker_id}", json={"status": "disabled"})
            assert done.status_code in (200, 204), done.text
            assert await read(grant, "/api/system/version") == 401
            assert ended(grant, caplog, "generation" if how == "change" else "session_ended")
            if how == "disable":
                assert (await admin.patch(f"/api/accounts/{people.asker_id}", json={"status": "active"})).status_code == 200
            assert await read(grant, "/api/system/version") == 401 and refusals(caplog)[-1] == ("not_live", False)


WAYS = ["sign-out", "another organization", "second factor removed", "passkeys removed", "own passkey removed", "expiry"]


@pytest.mark.parametrize("way", WAYS)
async def test_the_end_of_the_session_that_asked_ends_its_run(people, second, read, caplog, way) -> None:
    caplog.set_level(logging.WARNING, logger="app.core.auth")
    key = SoftPasskey()

    async def add_passkey(browser: httpx.AsyncClient) -> str:
        options = await browser.post("/api/auth/passkeys/options", json={"currentPassword": PASSWORD})
        assert options.status_code == 200, options.text
        added = await browser.post(
            "/api/auth/passkeys", json={"name": "Laptop", "credential": key.create(options.json()["publicKey"], origin=ORIGIN)}
        )
        assert added.status_code == 201, added.text
        return added.json()["id"]

    async def passkey_sign_in(browser: httpx.AsyncClient) -> None:
        options = await browser.post("/api/auth/login/passkey/options")
        answer = {"credential": key.get(options.json()["publicKey"], origin=ORIGIN)}
        assert (await browser.post("/api/auth/login/passkey", json=answer)).status_code == 200
        browser.headers["X-CSRF-Token"] = browser.cookies.get("loon_csrf", "")

    async with client() as asker, client() as elsewhere, client() as admin:
        await sign_in(asker, people.asker)
        await sign_in(elsewhere, people.asker)  # the same person, signed in on another machine
        await sign_in(admin, people.admin)
        if way == "second factor removed":
            totp = pyotp.TOTP((await asker.post("/api/auth/mfa/enrol")).json()["secret"])
            assert (await asker.post("/api/auth/mfa/confirm", json={"code": totp.now()})).status_code == 200
        elif way == "passkeys removed":
            await add_passkey(asker)
        elif way == "own passkey removed":
            passkey_id = await add_passkey(elsewhere)
            await passkey_sign_in(elsewhere)  # recent proof, for the removal below
            await passkey_sign_in(asker)  # the session that asks is one the passkey signed in

        async with a_run(asker) as grant:
            assert isinstance(await read(grant, "/api/system/version"), dict)
            if way == "sign-out":
                assert (await asker.post("/api/auth/logout")).status_code == 204
            elif way == "another organization":
                assert (await asker.post("/api/auth/switch-tenant", json={"tenantId": str(second)})).status_code == 200
            elif way == "second factor removed":
                assert (await admin.delete(f"/api/accounts/{people.asker_id}/mfa")).status_code == 204
            elif way == "passkeys removed":
                assert (await admin.delete(f"/api/accounts/{people.asker_id}/passkeys")).status_code == 204
            elif way == "own passkey removed":
                assert (await elsewhere.delete(f"/api/auth/passkeys/{passkey_id}")).status_code == 204
            else:
                await change(update(UserSession).where(UserSession.id == grant.session_id).values(expires_at=datetime.now(UTC)))
            assert await read(grant, "/api/system/version") == 401 and ended(grant, caplog, "session_ended")
            if way in ("sign-out", "another organization", "expiry"):
                # The person is still signed in on the other machine. That is not the session that asked.
                assert (await elsewhere.get("/api/auth/me")).status_code == 200
            assert await read(grant, "/api/system/version") == 401 and refusals(caplog)[-1] == ("not_live", False)


async def test_another_session_of_the_same_person_ending_does_not_end_the_run(people, read) -> None:
    async with client() as asker, client() as elsewhere:
        await sign_in(asker, people.asker)
        await sign_in(elsewhere, people.asker)
        async with a_run(asker) as grant:
            assert (await elsewhere.post("/api/auth/logout")).status_code == 204
            assert isinstance(await read(grant, "/api/system/version"), dict) and run_grant.live(grant) is grant


# One fact changed in the database and nothing else, so each of the sign-in's checks is shown to
# refuse on its own, whatever the operation that would cause it also does.
ALONE = {
    "the session is revoked": ("session_ended", lambda g, p: _session(g, revoked_at=datetime.now(UTC))),
    "the session has expired": ("session_ended", lambda g, p: _session(g, expires_at=datetime.now(UTC) - timedelta(seconds=1))),
    "the session's row is gone": ("session_ended", lambda g, p: delete(UserSession).where(UserSession.id == g.session_id)),
    "the session is another account's": ("session_ended", lambda g, p: _session(g, account_id=p.viewer_id)),
    "the account is disabled": ("inactive", lambda g, p: _account(g, status="disabled")),
    "the account's generation moved": ("generation", lambda g, p: _account(g, credential_generation=g.credential_generation + 1)),
    "the session's generation is not the account's": (
        "generation",
        lambda g, p: _session(g, credential_generation=g.credential_generation + 1),
    ),
    "every role is gone": ("no_permissions", lambda g, p: delete(AccountRole).where(AccountRole.account_id == g.account_id)),
    "the organization now asks for a second factor": (
        "second_factor_owed",
        lambda g, p: update(Tenant).where(Tenant.id == OPERATIONAL_TENANT_ID).values(mfa_required="everyone"),
    ),
}


def _session(grant: RunGrant, **values):
    return update(UserSession).where(UserSession.id == grant.session_id).values(**values)


def _account(grant: RunGrant, **values):
    return update(Account).where(Account.id == grant.account_id).values(**values)


@pytest.mark.parametrize("fact", ALONE)
async def test_each_fact_the_sign_in_rereads_refuses_the_run_on_its_own(people, read, caplog, fact) -> None:
    caplog.set_level(logging.WARNING, logger="app.core.auth")
    caplog.handler.addFilter(ContextFilter())
    reason, statement = ALONE[fact]
    async with client() as asker:
        await sign_in(asker, people.asker)
        async with a_run(asker) as grant:
            for _ in range(2):
                assert isinstance(await read(grant, "/api/system/version"), dict)
            await change(statement(grant, people))
            assert await answered("GET", "/api/system/version", carrying(grant)) == (401, SIGNED_OUT)
            assert ended(grant, caplog, reason), refusals(caplog)
            (line,) = [record for record in caplog.records if hasattr(record, "run_ended")]
            assert (line.run_id, line.account_id) == (str(grant.run_id), people.asker_id)
            # The line is the run's, though the read began in the context of the person's own request.
            assert (line.actor_type, line.actor_label) == ("agent_run", f"{people.asker} via agent run {grant.run_id}")


async def test_a_session_that_owes_a_second_factor_starts_no_run(people) -> None:
    await set_policy("everyone")
    async with client() as asker:
        await sign_in(asker, people.asker)
        principal = await asking(asker)
        assert principal.mfa_enrolment_required
        with pytest.raises(RunRefused) as raised, run_grant.acting_for(principal, uuid.uuid4()):
            pytest.fail("a run started")
        assert (raised.value.reason, raised.value.detail) == ("second_factor_owed", MFA_ENROLMENT_REQUIRED)


async def test_a_person_with_none_of_the_read_permissions_starts_no_run(people) -> None:
    await change(delete(AccountRole).where(AccountRole.account_id == people.viewer_id))
    async with client() as viewer:
        await sign_in(viewer, people.viewer)
        principal = await asking(viewer)
        assert principal.auth_method == "session" and principal.permissions == frozenset()
        run_id = uuid.uuid4()
        with pytest.raises(RunRefused) as raised, run_grant.acting_for(principal, run_id):
            pytest.fail("a run started")
        assert raised.value.reason == "no_read_permissions"
    started = [row for row in trail(OPERATIONAL_TENANT_ID, "agent.run.started") if row["target_id"] == str(run_id)]
    assert started == [] and run_grant._live == {}


# --- who may start one, and what a run's own principal is -------------------------------------


async def test_only_a_signed_in_session_starts_a_run_and_a_runs_own_principal_starts_none(people, read, monkeypatch) -> None:
    personal = await minted(people.asker_id, ["device:read", "app:read"])
    connection = await minted(people.asker_id, ["mcp:connect", "device:read"], name="an MCP client")
    by_token = await asking(bearer=personal)
    assert (by_token.auth_method, by_token.session) == ("api_token", None) and by_token.token is not None

    async def as_connection():
        async with session_for_tenant(IDENTITY_RESOLUTION_TENANT_ID) as db:
            return await resolve_grant(db, connection, require_enabled=False)

    by_connection = await asyncio.create_task(as_connection())
    assert Permission.MCP_CONNECT in by_connection.permissions

    made: list[Principal] = []
    real = auth._authenticate_run

    async def seen(db, request):
        principal = await real(db, request)
        made.append(principal)
        return principal

    monkeypatch.setattr(auth, "_authenticate_run", seen)
    async with client() as asker:
        await sign_in(asker, people.asker)
        async with a_run(asker) as grant:
            assert isinstance(await read(grant, "/api/system/version"), dict)
    (as_run,) = made
    assert (as_run.auth_method, as_run.session, as_run.token) == ("agent_run", None, None)
    assert (as_run.account.id, as_run.permissions, as_run.tenant_id) == (
        people.asker_id,
        grant.permissions,
        OPERATIONAL_TENANT_ID,
    )
    assert not as_run.mfa_enrolment_required

    for principal in (by_token, by_connection, as_run):
        with pytest.raises(RunRefused) as raised, run_grant.acting_for(principal, uuid.uuid4()):
            pytest.fail("a run started")
        assert raised.value.reason == "not_a_session"
    assert run_grant._live == {}


async def test_a_runs_id_opens_nothing_at_the_mcp_endpoint(people) -> None:
    # The endpoint's session manager is not started here: it starts once in a process, and the
    # suite's own MCP tests start it. A refusal is answered before it is reached, and a credential
    # the endpoint took would fail here as an error from the manager, never as a 401.
    async with client() as asker, client() as outside:
        await sign_in(asker, people.asker)
        async with a_run(asker) as grant:
            for bearer in (str(grant.run_id), grant.run_id.hex, grant.session_id):
                answer = await outside.post(
                    "/mcp",
                    headers={
                        "Authorization": f"Bearer {bearer}",
                        "Accept": "application/json, text/event-stream",
                        "MCP-Protocol-Version": LATEST_PROTOCOL_VERSION,
                    },
                    json={"jsonrpc": "2.0", "id": "1", "method": "tools/list", "params": {}},
                )
                assert answer.status_code == 401, answer.text
            assert run_grant.live(grant) is grant


# --- a run's reads are not its person's activity -----------------------------------------------


async def test_a_runs_reads_write_nothing_to_the_session_and_set_no_cookie(people, read) -> None:
    async with client() as asker:
        await sign_in(asker, people.asker)
        async with a_run(asker) as grant:
            # Long enough ago that a request of the person's own would slide the session.
            long_ago = datetime.now(UTC) - timedelta(hours=2)
            await change(_session(grant, last_seen_at=long_ago, expires_at=long_ago + timedelta(hours=3)))
            before = await session_row(grant.session_id)
            for path in ("/api/devices", "/api/system/version", "/api/mdm/connections", "/api/auth/me", "/api/runs"):
                sent: list[tuple[bytes, bytes]] = []
                status, _ = await answered("GET", path, carrying(grant), sent=sent)
                assert status in (200, 403) and not [name for name, _ in sent if name.lower() == b"set-cookie"], path
            after = await session_row(grant.session_id)
            assert (after.last_seen_at, after.expires_at, after.revoked_at) == (before.last_seen_at, before.expires_at, None)
            assert after.last_seen_at == long_ago

            # The person's own request does slide it, and the run reads on.
            answer = await asker.get("/api/auth/me")
            assert answer.status_code == 200 and "set-cookie" in answer.headers
            assert (await session_row(grant.session_id)).last_seen_at > long_ago
            assert isinstance(await read(grant, "/api/system/version"), dict)


# --- the audit trail ----------------------------------------------------------------------------


async def test_the_start_of_a_run_is_in_the_trail_before_its_first_read(people, read) -> None:
    async with client() as asker:
        await sign_in(asker, people.asker)
        async with a_run(asker) as grant:
            (record,) = trail(OPERATIONAL_TENANT_ID, "agent.run.started", grant)
            assert isinstance(await read(grant, "/api/devices", pageSize=1), dict)
    assert trail(OPERATIONAL_TENANT_ID, "agent.run.started", grant) == [record], "one record for a run, and none at its end"
    assert (record["actor_type"], record["actor_id"], record["actor_label"]) == ("account", people.asker_id, people.asker)
    assert (record["target_type"], record["target_id"], record["outcome"]) == ("agent_run", str(grant.run_id), "success")
    assert record["metadata"]["permissions"] == sorted(permission.value for permission in run_grant.RUN_PERMISSIONS)
    assert record["metadata"]["lifetime_seconds"] == run_grant.lifetime_seconds()
    assert grant.session_id not in str(record), "the record names the run and the person, never the session"


async def test_no_session_and_no_token_is_ever_recorded_as_a_run(people, read) -> None:
    """The actor type is set where the sign-in takes the grant, and nowhere a person's words reach:
    a token named like a run's label is still a token's."""
    async with client() as viewer, client() as asker:
        await sign_in(viewer, people.viewer)
        await sign_in(asker, people.asker)
        async with a_run(asker) as grant:
            label = f"{people.asker} via agent run {grant.run_id}"
            token = await minted(people.viewer_id, ["device:read"], name=label)
            assert (await viewer.get("/api/mdm/connections")).status_code == 403
            async with client() as bearer:
                bearer.headers["Authorization"] = f"Bearer {token}"
                assert (await bearer.get("/api/mdm/connections")).status_code == 403
    rows = [row for row in trail(OPERATIONAL_TENANT_ID, "authz.denied") if people.viewer in (row["actor_label"] or "")]
    assert [row["actor_type"] for row in rows] == ["account", "api_token"]
    assert rows[1]["actor_label"] == f"{people.viewer} via token {label!r}" and rows[1]["actor_id"] != str(grant.run_id)


# --- a grant beside another credential, and a grant offered over the network -------------------


async def test_a_grant_never_also_signs_in_as_a_token_or_a_session(people, caplog) -> None:
    caplog.set_level(logging.WARNING, logger="app.core.auth")
    token = await minted(people.asker_id, ["device:read"])
    async with client() as asker:
        await sign_in(asker, people.asker)
        bearer = (b"authorization", f"Bearer {token}".encode())
        cookie = (b"cookie", f"loon_session={asker.cookies.get('loon_session')}".encode())
        marked = {MARKER_KEY: MCP_DISPATCH_MARKER}
        # Each credential is good on its own.
        assert (await answered("GET", "/api/devices", marked, headers=[bearer]))[0] == 200
        assert (await answered("GET", "/api/devices", headers=[cookie]))[0] == 200

        for header in (bearer, cookie):
            async with a_run(asker) as grant:
                assert await answered("GET", "/api/devices", carrying(grant), headers=[header]) == (401, SIGNED_OUT)
                assert run_grant.live(grant) is None, "the pair ends the run"
        assert refusals(caplog) == [("second_credential", True)] * 2
        caplog.clear()
        # A grant that is over, beside a good credential: still refused as a run, never let in as the other.
        for header in (bearer, cookie):
            assert await answered("GET", "/api/devices", carrying(grant), headers=[header]) == (401, SIGNED_OUT)
        assert await answered("GET", "/api/devices", {RUN_GRANT_KEY: None}, headers=[cookie]) == (401, SIGNED_OUT)
        assert refusals(caplog) == [("not_live", False)] * 3


async def test_a_run_named_by_a_signed_in_client_is_that_clients_own_request_and_no_more(people) -> None:
    async with client() as asker, client() as viewer:
        await sign_in(asker, people.asker)
        await sign_in(viewer, people.viewer)
        async with a_run(asker) as grant:
            session_cookie = viewer.cookies.get("loon_session")
            for offer in offers(grant.run_id):
                for name, value in offer.pop("cookies", {}).items():
                    viewer.cookies.set(name, value)
                if "Authorization" in offer.get("headers", {}):
                    continue  # a bearer header takes a request off the session path: tested below
                refused = await viewer.request("GET", "/api/mdm/connections", **offer)
                assert (refused.status_code, refused.json()) == (403, {"detail": "Insufficient permissions"}), offer
                assert (await viewer.request("GET", "/api/devices", **offer)).status_code == 200
            assert viewer.cookies.get("loon_session") == session_cookie

            async with client() as outside:
                for value in (str(grant.run_id), grant.session_id, grant.run_id.hex):
                    outside.cookies.set("loon_session", value)
                    assert (await outside.get("/api/devices")).status_code == 401
                    for scheme in ("Bearer", "Bearer loon_", "RunGrant"):
                        answer = await outside.get("/api/devices", headers={"Authorization": f"{scheme}{value}"})
                        assert answer.status_code == 401
                shaped = f"loon_{grant.run_id.hex}_{secrets.token_urlsafe(16)}"
                assert (await outside.get("/api/devices", headers={"Authorization": f"Bearer {shaped}"})).status_code == 401
            assert run_grant.live(grant) is grant
    denied = [row for row in trail(OPERATIONAL_TENANT_ID, "authz.denied") if row["actor_id"] == people.viewer_id]
    assert denied and {row["actor_type"] for row in denied} == {"account"}
    assert not trail(OPERATIONAL_TENANT_ID, "authz.denied", grant), "nothing was refused, or read, as the run"
