"""A credential written while its account is being contained does not outlive the containment.

Disabling an account, an administrator's password reset and a password change each end the
account's credentials with an UPDATE that sees only rows already committed. A sign-in that
checked the old password, a token mint or a tenant switch that authenticated before the
containment, and a second sign-in step begun before it, all write their credential after it.
The account's credential generation is what ends those (app.core.auth.next_credential_generation):
each test below holds one such request between its check and its write, lets the containment
commit, releases it, and asks what it wrote to authenticate.

The holds make the interleaving happen every time, as tests/test_integrity_races_db.py does; a
test that fired the two requests at once would pass whenever the window happened not to open.
"""

from __future__ import annotations

import asyncio
import os
import time
import uuid as uuidlib
from datetime import UTC, datetime
from types import SimpleNamespace

import httpx
import pyotp
import pytest
import pytest_asyncio
from sqlalchemy import delete, select, text

from app.core.database import session_for_tenant, unscoped_session
from app.core.tenancy import OPERATIONAL_TENANT_ID

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]
OLD, NEW, THEIRS = "generation-the-old-password", "generation-the-new-password", "generation-a-password-of-theirs"


def _client() -> httpx.AsyncClient:
    from app.main import app

    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, raise_app_exceptions=False), base_url="https://generation.example.com"
    )


def _bearer(token: str) -> httpx.AsyncClient:
    client = _client()
    client.headers["Authorization"] = f"Bearer {token}"
    return client


async def _sign_in(client: httpx.AsyncClient, email: str, password: str = OLD) -> httpx.Response:
    answer = await client.post("/api/auth/login", json={"email": email, "password": password})
    client.headers["X-CSRF-Token"] = client.cookies.get("loon_csrf", "")
    return answer


@pytest_asyncio.fixture(loop_scope="session")
async def people(tenant_ready):
    """An owner (an analyst: it may mint tokens) and an administrator of this test's own, so a
    password one test resets is not the next one's. Every row they leave is removed afterwards."""
    from app.core.bootstrap import create_account
    from app.models.schema import Account, AccountRole, AccountTenant, ApiToken, AuthIdentity, LoginAttempt, UserSession

    tag = uuidlib.uuid4().hex[:10]
    owner, admin = f"generation-owner-{tag}@example.com", f"generation-admin-{tag}@example.com"
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        owner_account, _ = await create_account(db, email=owner, display_name=owner, password=OLD, roles=("analyst",))
        admin_account, _ = await create_account(db, email=admin, display_name=admin, password=OLD, roles=("admin",))
        await db.commit()
    ids = [owner_account.id, admin_account.id]
    yield SimpleNamespace(owner=owner, owner_id=owner_account.id, admin=admin)
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        for model in (UserSession, ApiToken, AccountTenant, AuthIdentity, AccountRole):
            await db.execute(delete(model).where(model.account_id.in_(ids)))
        await db.execute(delete(Account).where(Account.id.in_(ids)))
        await db.execute(delete(LoginAttempt).where(LoginAttempt.identifier.in_([owner, admin])))
        await db.commit()


@pytest.fixture
def hold(monkeypatch):
    """Stop the first call of a step until released. `hold(module, "name")` arms it on the
    module's own attribute; `reached` is set when the held call arrives."""

    def arm(module, name: str) -> SimpleNamespace:
        gate = SimpleNamespace(reached=asyncio.Event(), release=asyncio.Event(), armed=True)
        real = getattr(module, name)

        def held(*args, **kwargs):
            async def step():
                if gate.armed:
                    gate.armed = False
                    gate.reached.set()
                    await gate.release.wait()
                return await real(*args, **kwargs)

            return step()

        monkeypatch.setattr(module, name, held)
        return gate

    return arm


@pytest.fixture
def hold_context(monkeypatch):
    """`hold` for an async context manager: the first entry waits until released."""
    from contextlib import asynccontextmanager

    def arm(module, name: str) -> SimpleNamespace:
        gate = SimpleNamespace(reached=asyncio.Event(), release=asyncio.Event(), armed=True)
        real = getattr(module, name)

        @asynccontextmanager
        async def held(*args, **kwargs):
            if gate.armed:
                gate.armed = False
                gate.reached.set()
                await gate.release.wait()
            async with real(*args, **kwargs):
                yield

        monkeypatch.setattr(module, name, held)
        return gate

    return arm


async def _contain(how: str, people, own: httpx.AsyncClient | None = None) -> int:
    """The containment, as its operator runs it: the owner's change on My Account (from `own`),
    or the administrator's reset or disable on the Accounts settings page."""
    if how == "change":
        return (await own.post("/api/auth/change-password", json={"currentPassword": OLD, "newPassword": NEW})).status_code
    async with _client() as admin:
        assert (await _sign_in(admin, people.admin)).status_code == 200
        if how == "reset":
            answer = await admin.post(f"/api/accounts/{people.owner_id}/reset-password", json={"newPassword": NEW})
        else:
            answer = await admin.patch(f"/api/accounts/{people.owner_id}", json={"status": "disabled"})
        return answer.status_code


async def _enable(people) -> None:
    async with _client() as admin:
        assert (await _sign_in(admin, people.admin)).status_code == 200
        assert (await admin.patch(f"/api/accounts/{people.owner_id}", json={"status": "active"})).status_code == 200


@pytest.mark.parametrize("how", ["change", "reset"])
async def test_a_sign_in_that_checked_the_old_password_ends_with_the_change(people, hold, how):
    """Its password was accepted before the change committed and its session written after;
    the session is refused, while the owner's own (for a change) and the new password work."""
    from app.api import auth as auth_module

    async with _client() as own, _client() as other:
        assert (await _sign_in(own, people.owner)).status_code == 200
        gate = hold(auth_module, "create_session")
        signing_in = asyncio.create_task(_sign_in(other, people.owner))
        await asyncio.wait_for(gate.reached.wait(), 10)
        assert await _contain(how, people, own) == 204
        gate.release.set()
        assert (await signing_in).status_code == 200  # written, but under the generation the change left
        assert (await other.get("/api/auth/me")).status_code == 401
        assert (await own.get("/api/auth/me")).status_code == (200 if how == "change" else 401)
    async with _client() as later:
        assert (await _sign_in(later, people.owner)).status_code == 401
        assert (await _sign_in(later, people.owner, NEW)).status_code == 200
        assert (await later.get("/api/auth/me")).status_code == 200


@pytest.mark.parametrize("how", ["reset", "disable"])
async def test_a_token_minted_while_the_account_is_contained_never_authenticates(people, hold_context, how):
    """The mint authenticated before the containment and wrote its row after it. Re-enabling a
    disabled account does not bring the token back, and the owner's token list does not show it."""
    from app.api import tokens as tokens_module

    async with _client() as own:
        assert (await _sign_in(own, people.owner)).status_code == 200
        gate = hold_context(tokens_module, "_at_token_home")
        minting = asyncio.create_task(own.post("/api/auth/tokens", json={"name": "minted-during-containment"}))
        await asyncio.wait_for(gate.reached.wait(), 10)
        assert await _contain(how, people) == (204 if how == "reset" else 200)
        if how == "disable":
            await _enable(people)
        gate.release.set()
        minted = await minting
        assert minted.status_code == 201, minted.text
    async with _client() as again:
        assert (await _sign_in(again, people.owner, NEW if how == "reset" else OLD)).status_code == 200
        listed = (await again.get("/api/auth/tokens")).json()
        assert "minted-during-containment" not in {token["name"] for token in listed}
    async with _bearer(minted.json()["token"]) as bearer:
        assert (await bearer.get("/api/auth/me")).status_code == 401
        assert (await bearer.get("/api/auth/me")).status_code == 401  # and stays refused


async def test_a_tenant_switch_during_a_reset_leaves_no_live_session(people, hold):
    """The switch revokes the session it was made with and writes a new one, holding the account
    row's lock from before the first until the second commits (lock_active_session, #955). A reset
    started between the two waits on that lock, then ends the new session with the rest."""
    from sqlalchemy import text

    from app.api import auth as auth_module
    from app.models.schema import AccountTenant, SessionTenant, Tenant, UserSession

    tenant_id = uuidlib.uuid4()
    async with unscoped_session() as unscoped:
        unscoped.add(Tenant(id=tenant_id, slug=f"generation-{tenant_id.hex[:8]}", name="Generation second", kind="operational"))
        await unscoped.commit()
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        db.add(AccountTenant(account_id=people.owner_id, tenant_id=tenant_id, roles=["analyst"]))
        await db.commit()
    try:
        async with _client() as own:
            assert (await _sign_in(own, people.owner)).status_code == 200
            gate = hold(auth_module, "create_session")
            switching = asyncio.create_task(own.post("/api/auth/switch-tenant", json={"tenantId": str(tenant_id)}))
            await asyncio.wait_for(gate.reached.wait(), 10)
            resetting = asyncio.create_task(_contain("reset", people))
            waiting = text(
                "SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock' AND datname = current_database()"
            )
            for _ in range(500):
                async with session_for_tenant(OPERATIONAL_TENANT_ID) as observer:
                    if await observer.scalar(waiting):
                        break
                await asyncio.sleep(0.01)
            else:
                pytest.fail("the reset never waited on the account row the switch holds")
            assert not resetting.done()
            gate.release.set()
            assert (await switching).status_code == 200
            assert await resetting == 204
            assert (await own.get("/api/auth/me")).status_code == 401  # the switched session's cookie
    finally:
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
            hashes = select(SessionTenant.token_hash).where(SessionTenant.tenant_id == tenant_id)
            await db.execute(delete(UserSession).where(UserSession.token_hash.in_(hashes)))
            await db.execute(delete(AccountTenant).where(AccountTenant.tenant_id == tenant_id))
            await db.commit()
        async with unscoped_session() as unscoped:
            await unscoped.execute(delete(Tenant).where(Tenant.id == tenant_id))
            await unscoped.commit()


@pytest.fixture
def hold_after_the_password_check(monkeypatch):
    """Stop a password change at its first database statement after it checked the current
    password and hashed the new one, before it writes anything. Both of those are synchronous,
    so the hold is the next statement the request sends, whatever that statement is."""
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.api import auth as auth_module

    gate = SimpleNamespace(reached=asyncio.Event(), release=asyncio.Event(), checked=False)
    real_hash, real_execute = auth_module.hash_password, AsyncSession.execute

    def hashed(password):
        gate.checked = True
        return real_hash(password)

    async def execute(self, *args, **kwargs):
        if gate.checked:
            gate.checked = False
            gate.reached.set()
            await gate.release.wait()
        return await real_execute(self, *args, **kwargs)

    monkeypatch.setattr(auth_module, "hash_password", hashed)
    monkeypatch.setattr(AsyncSession, "execute", execute)
    return gate


async def test_a_password_change_in_flight_does_not_replace_an_administrators_reset(people, hold_after_the_password_check):
    """The change checked the current password before the reset committed. It is refused, with a
    sentence saying so, and the administrator's password is the one that signs in."""
    async with _client() as own:
        assert (await _sign_in(own, people.owner)).status_code == 200
        gate = hold_after_the_password_check
        changing = asyncio.create_task(
            own.post("/api/auth/change-password", json={"currentPassword": OLD, "newPassword": THEIRS})
        )
        await asyncio.wait_for(gate.reached.wait(), 10)
        assert await _contain("reset", people) == 204
        gate.release.set()
        changed = await changing
    assert changed.status_code == 409 and "changed or reset elsewhere" in changed.json()["detail"], changed.text
    async with _client() as later:
        assert (await _sign_in(later, people.owner, THEIRS)).status_code == 401
        assert (await _sign_in(later, people.owner, NEW)).status_code == 200


async def test_two_password_changes_in_one_session_cannot_both_use_the_old_password(people, hold):
    """Refreshing the surviving session under lock must not refresh the password check."""
    from app.api import auth as auth_module

    async with _client() as own:
        assert (await _sign_in(own, people.owner)).status_code == 200
        gate = hold(auth_module, "authorize_factor_change")
        earlier = asyncio.create_task(own.post("/api/auth/change-password", json={"currentPassword": OLD, "newPassword": THEIRS}))
        await asyncio.wait_for(gate.reached.wait(), 10)
        try:
            winner = await own.post("/api/auth/change-password", json={"currentPassword": OLD, "newPassword": NEW})
        finally:
            gate.release.set()
        refused = await earlier
        assert refused.status_code == 409 and "changed or reset elsewhere" in refused.json()["detail"]
        assert winner.status_code == 204
    async with _client() as later:
        assert (await _sign_in(later, people.owner, THEIRS)).status_code == 401
        assert (await _sign_in(later, people.owner, NEW)).status_code == 200


async def test_signing_out_during_a_password_change_asks_for_a_new_session(people, hold, monkeypatch):
    from unittest.mock import Mock

    from app.api import auth as auth_module

    recorded = Mock(wraps=auth_module.audit)
    monkeypatch.setattr(auth_module, "audit", recorded)

    async with _client() as own:
        assert (await _sign_in(own, people.owner)).status_code == 200
        gate = hold(auth_module, "authorize_factor_change")
        changing = asyncio.create_task(own.post("/api/auth/change-password", json={"currentPassword": OLD, "newPassword": NEW}))
        await asyncio.wait_for(gate.reached.wait(), 10)
        try:
            assert (await own.post("/api/auth/logout")).status_code == 204
        finally:
            gate.release.set()
        refused = await changing
        assert refused.status_code == 409
        assert "session ended" in refused.json()["detail"]
        assert recorded.call_args.kwargs["reason"] == "session_ended"
        assert (await _sign_in(own, people.owner, OLD)).status_code == 200


async def test_a_second_step_begun_before_a_reset_does_not_finish_after_it(people):
    """The password step's challenge carries the generation it was issued under: after a reset,
    a valid code with it is refused, and the new password's challenge takes the same code."""
    from app.models.schema import AuthIdentity

    secret = pyotp.random_base32()
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        db.add(
            AuthIdentity(
                account_id=people.owner_id,
                provider="totp",
                subject=people.owner_id,
                secret_encrypted=secret,
                confirmed_at=datetime.now(UTC),
            )
        )
        await db.commit()
    async with _client() as other:
        stepped = await _sign_in(other, people.owner)
        assert stepped.status_code == 202, stepped.text
        assert await _contain("reset", people) == 204
        refused = await other.post(
            "/api/auth/login/mfa", json={"challenge": stepped.json()["challenge"], "code": pyotp.TOTP(secret).now()}
        )
        assert refused.status_code == 401 and "Start again from the password step" in refused.json()["detail"]
        assert "loon_session" not in other.cookies
    async with _client() as owner:
        stepped = await _sign_in(owner, people.owner, NEW)
        assert stepped.status_code == 202
        code = pyotp.TOTP(secret).now()
        finished = await owner.post("/api/auth/login/mfa", json={"challenge": stepped.json()["challenge"], "code": code})
        assert finished.status_code == 200, finished.text
        assert (await owner.get("/api/auth/me")).status_code == 200


async def _wait_for_the_reset_to_reach_the_second_step_rows() -> None:
    """Until a DELETE of lockout rows is waiting on a lock: the reset's own statement, behind the
    held sign-in. Read from a session of its own, each time from a fresh activity snapshot."""
    blocked = text(
        "SELECT EXISTS(SELECT FROM pg_stat_activity WHERE datname = current_database()"
        " AND wait_event_type = 'Lock' AND query LIKE 'DELETE FROM login_attempts%')"
    )
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db, asyncio.timeout(10):
        while True:
            await db.execute(text("SELECT pg_stat_clear_snapshot()"))
            if await db.scalar(blocked):
                return
            await asyncio.sleep(0.01)


async def test_a_second_step_finishing_as_a_reset_commits_is_not_deadlocked_with_it(people, hold):
    """A reset drops the account's second-step counts (docs/auth-design.md §4.6), and so does a
    sign-in through the second step, which then still owes the account row a write. Held between
    the two, the sign-in keeps those rows from the reset; a reset still holding the account row
    would deadlock with it. Both finish, and the session ends with the old password."""
    from app.api import auth as auth_module
    from app.models.schema import AuthIdentity

    secret = pyotp.random_base32()
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        db.add(
            AuthIdentity(
                account_id=people.owner_id,
                provider="totp",
                subject=people.owner_id,
                secret_encrypted=secret,
                confirmed_at=datetime.now(UTC),
            )
        )
        await db.commit()
    totp = pyotp.TOTP(secret)
    async with _client() as other:
        stepped = await _sign_in(other, people.owner)
        assert stepped.status_code == 202, stepped.text
        gate = hold(auth_module, "create_session")
        finishing = asyncio.create_task(
            other.post("/api/auth/login/mfa", json={"challenge": stepped.json()["challenge"], "code": totp.now()})
        )
        await asyncio.wait_for(gate.reached.wait(), 10)
        resetting = asyncio.create_task(_contain("reset", people))
        try:
            await _wait_for_the_reset_to_reach_the_second_step_rows()
        finally:
            # Whatever the wait saw: a sign-in left held would keep its rows from the cleanup too.
            gate.release.set()
            await asyncio.wait([finishing, resetting])
        assert finishing.result().status_code == 200  # written, but under the generation the reset left
        assert resetting.result() == 204
        assert (await other.get("/api/auth/me")).status_code == 401
    async with _client() as owner:
        stepped = await _sign_in(owner, people.owner, NEW)
        assert stepped.status_code == 202, stepped.text
        code = totp.at(int(time.time()) + 30)  # the next step's: the held sign-in spent this one
        finished = await owner.post("/api/auth/login/mfa", json={"challenge": stepped.json()["challenge"], "code": code})
        assert finished.status_code == 200, finished.text


async def test_a_password_change_keeps_its_own_session_and_the_tokens_it_had(people, hold_context):
    """Tokens survive a self-change by design (docs/auth-design.md, Phase 5 notes); one being
    minted by a session the change ends does not."""
    from app.api import tokens as tokens_module

    async with _client() as own, _client() as other:
        assert (await _sign_in(own, people.owner)).status_code == 200
        assert (await _sign_in(other, people.owner)).status_code == 200
        kept = await own.post("/api/auth/tokens", json={"name": "minted-before-the-change"})
        assert kept.status_code == 201
        gate = hold_context(tokens_module, "_at_token_home")
        minting = asyncio.create_task(other.post("/api/auth/tokens", json={"name": "minted-during-the-change"}))
        await asyncio.wait_for(gate.reached.wait(), 10)
        assert await _contain("change", people, own) == 204
        gate.release.set()
        during = await minting
        assert during.status_code == 201
        assert (await own.get("/api/auth/me")).status_code == 200
        assert (await other.get("/api/auth/me")).status_code == 401
        listed = {token["name"] for token in (await own.get("/api/auth/tokens")).json()}
        assert listed == {"minted-before-the-change"}
    async with _bearer(kept.json()["token"]) as bearer:
        assert (await bearer.get("/api/auth/me")).status_code == 200
    async with _bearer(during.json()["token"]) as bearer:
        assert (await bearer.get("/api/auth/me")).status_code == 401
