"""What ends the second step's account lock before its hour is up, and what does not
(docs/auth-design.md §4.6), against real Postgres.

Ten refused codes lock an account's second step for an hour, from every address, and the refusal
tells the owner to ask an administrator to reset the password. These pin that the reset then lets
the new password and the right code in, that removing the factor does the same for the factor set
up next, and that nothing else ends it: another account's reset, an API token asking for one, a
disable and re-enable, the owner's own password change. Every caller is an in-process client
whose TCP peer address is set on the transport, as tests/test_second_step_budget_db.py does it.
"""

# ruff: noqa: F811 — imported pytest fixtures are injected by name.
from __future__ import annotations

import os
import time
import uuid as uuidlib
from datetime import UTC, datetime
from types import SimpleNamespace

import httpx
import pyotp
import pytest
import pytest_asyncio
from sqlalchemy import delete, select

from app.core import mfa
from app.core.database import session_for_tenant
from app.core.tenancy import OPERATIONAL_TENANT_ID
from tests.test_tenant_switch_db import ADMIN, _signed_in, second_tenant  # noqa: F401
from tests.test_tenant_switch_db import accounts as switch_accounts  # noqa: F401

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]
OLD, NEW = "lock-reset-the-old-password", "lock-reset-the-new-password"
LOCKED = "locked for an hour, from every address"
SECOND_STEP_ROWS = "second step, "


def _client(address: str) -> httpx.AsyncClient:
    from app.main import app

    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, client=(address, 50000)), base_url="https://lock-reset.example.com"
    )


async def _sign_in(client: httpx.AsyncClient, email: str, password: str = OLD) -> httpx.Response:
    answer = await client.post("/api/auth/login", json={"email": email, "password": password})
    client.headers["X-CSRF-Token"] = client.cookies.get("loon_csrf", "")
    return answer


@pytest_asyncio.fixture(loop_scope="session")
async def accounts(tenant_ready):
    """Makes accounts of this test's own: `accounts("viewer", factor=True)` is a viewer with a
    confirmed second factor, its authenticator, and a session signed in before the factor was
    on. Every row they leave is removed afterwards."""
    from app.core.bootstrap import create_account
    from app.models.schema import Account, AccountRole, ApiToken, AuthIdentity, LoginAttempt, UserSession

    made: list[SimpleNamespace] = []

    async def make(role: str, *, factor: bool = False) -> SimpleNamespace:
        email = f"lock-reset-{role}-{uuidlib.uuid4().hex[:10]}@example.com"
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
            account, _ = await create_account(db, email=email, display_name=email, password=OLD, roles=(role,))
            await db.commit()
        person = SimpleNamespace(email=email, id=account.id, client=_client("192.0.2.1"), totp=None)
        made.append(person)
        assert (await _sign_in(person.client, email)).status_code == 200
        if factor:
            secret = mfa.mint_secret()
            async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
                db.add(
                    AuthIdentity(
                        account_id=account.id,
                        provider=mfa.PROVIDER,
                        subject=account.id,
                        secret_encrypted=secret,
                        confirmed_at=datetime.now(UTC),
                    )
                )
                await db.commit()
            person.totp = pyotp.TOTP(secret)
        return person

    yield make
    ids = [person.id for person in made]
    for person in made:
        await person.client.aclose()
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        for model in (UserSession, ApiToken, AuthIdentity, AccountRole):
            await db.execute(delete(model).where(model.account_id.in_(ids)))
        await db.execute(delete(Account).where(Account.id.in_(ids)))
        await db.execute(delete(LoginAttempt).where(LoginAttempt.identifier.in_([person.email for person in made])))
        await db.commit()


async def _challenge(email: str, password: str, address: str) -> str:
    async with _client(address) as caller:
        answer = await caller.post("/api/auth/login", json={"email": email, "password": password})
        assert answer.status_code == 202, answer.text
        return answer.json()["challenge"]


async def _answer(challenge: str, code: str, address: str) -> httpx.Response:
    async with _client(address) as caller:
        return await caller.post("/api/auth/login/mfa", json={"challenge": challenge, "code": code})


async def _right_code_answers(person: SimpleNamespace, password: str, address: str) -> httpx.Response:
    """A fresh password step and the right code, both from `address`. The code is the next
    step's: inside the window, and never one an earlier sign-in spent."""
    code = person.totp.at(int(time.time()) + 30)
    return await _answer(await _challenge(person.email, password, address), code, address)


def _wrong(totp: pyotp.TOTP) -> str:
    """A six-digit code that is right at no step near now, whatever the clock does meanwhile."""
    now = int(time.time())
    right = {totp.at(now + 30 * step) for step in range(-3, 4)}
    return next(code for code in (f"{n:06d}" for n in range(100000, 100010)) if code not in right)


async def _lock(person: SimpleNamespace, password: str = OLD) -> None:
    """Ten refused codes, each from an address of its own, over password steps of two more: the
    account's second step is locked, and says so to the right code from an address not seen yet."""
    for first in (1, 6):
        challenge = await _challenge(person.email, password, f"198.51.100.{first}")
        for host in range(first, first + 5):
            assert (await _answer(challenge, _wrong(person.totp), f"203.0.113.{host}")).status_code == 401
    locked = await _right_code_answers(person, password, "198.51.100.99")
    assert locked.status_code == 429 and LOCKED in locked.json()["detail"], locked.text


async def _attempt_rows(email: str) -> set[str]:
    """The `ip` of every lockout row kept for the account: addresses, and the second step's own."""
    from app.models.schema import LoginAttempt

    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        return set((await db.execute(select(LoginAttempt.ip).where(LoginAttempt.identifier == email))).scalars().all())


async def test_an_administrators_reset_ends_the_lock_for_the_new_password_and_the_right_code(accounts):
    owner, admin = await accounts("viewer", factor=True), await accounts("admin")
    await _lock(owner)
    reset = await admin.client.post(f"/api/accounts/{owner.id}/reset-password", json={"newPassword": NEW})
    assert reset.status_code == 204, reset.text

    # The account's count, its lock and its challenges' rows went with the old password. The
    # addresses' own counts did not: they are the password step's lockout as well.
    rows = await _attempt_rows(owner.email)
    assert not {row for row in rows if row.startswith(SECOND_STEP_ROWS)}
    assert {f"203.0.113.{host}" for host in range(1, 6)} <= rows

    # The old password starts nothing now; the new one and the right code sign in.
    async with _client("198.51.100.20") as caller:
        assert (await _sign_in(caller, owner.email)).status_code == 401
    signed = await _right_code_answers(owner, NEW, "198.51.100.21")
    assert signed.status_code == 200 and signed.json()["email"] == owner.email, signed.text

    # The new password's second step is counted like any other: ten refused codes lock it again.
    await _lock(owner, NEW)


async def test_a_reset_account_that_was_never_locked_signs_in_with_the_right_code(accounts):
    owner, admin = await accounts("viewer", factor=True), await accounts("admin")
    reset = await admin.client.post(f"/api/accounts/{owner.id}/reset-password", json={"newPassword": NEW})
    assert reset.status_code == 204, reset.text
    assert (await _right_code_answers(owner, NEW, "198.51.100.21")).status_code == 200


async def test_the_lock_holds_for_an_account_no_administrator_has_reset(accounts):
    owner, other = await accounts("viewer", factor=True), await accounts("viewer", factor=True)
    admin = await accounts("admin")
    first = await _sign_in(owner.client, owner.email)
    proof = await owner.client.post(
        "/api/auth/login/mfa", json={"challenge": first.json()["challenge"], "code": owner.totp.now()}
    )
    assert proof.status_code == 200
    owner.client.headers["X-CSRF-Token"] = owner.client.cookies["loon_csrf"]
    await _lock(owner)
    await _lock(other)

    async def still_locked(password: str, address: str) -> bool:
        answer = await _right_code_answers(owner, password, address)
        return answer.status_code == 429 and LOCKED in answer.json()["detail"]

    # Another account's reset ends that account's lock and no one else's.
    assert (await admin.client.post(f"/api/accounts/{other.id}/reset-password", json={"newPassword": NEW})).status_code == 204
    assert (await _right_code_answers(other, NEW, "198.51.100.30")).status_code == 200
    assert await still_locked(OLD, "198.51.100.31")

    # An API token cannot ask for the reset, an administrator's included, so it cannot end the lock.
    token = (await admin.client.post("/api/auth/tokens", json={"name": "lock-reset"})).json()["token"]
    async with _client("198.51.100.32") as bearer:
        bearer.headers["Authorization"] = f"Bearer {token}"
        refused = await bearer.post(f"/api/accounts/{owner.id}/reset-password", json={"newPassword": NEW})
    assert refused.status_code == 403, refused.text
    assert await still_locked(OLD, "198.51.100.33")

    # The owner's own change, from the session signed in before the lock, does not end it: that
    # takes a recently verified session and the current password, not another administrator.
    changed = await owner.client.post("/api/auth/change-password", json={"currentPassword": OLD, "newPassword": NEW})
    assert changed.status_code == 204, changed.text
    assert await still_locked(NEW, "198.51.100.34")

    # Disabling and enabling the account changes neither its password nor its factor.
    for status in ("disabled", "active"):
        assert (await admin.client.patch(f"/api/accounts/{owner.id}", json={"status": status})).status_code == 200
    assert await still_locked(NEW, "198.51.100.35")


async def test_removing_the_factor_ends_the_lock_for_the_factor_set_up_next(accounts):
    owner, admin = await accounts("viewer", factor=True), await accounts("admin")
    await _lock(owner)
    assert (await admin.client.delete(f"/api/accounts/{owner.id}/mfa")).status_code == 204
    assert not {row for row in await _attempt_rows(owner.email) if row.startswith(SECOND_STEP_ROWS)}

    # The password alone signs in, and sets a factor up again on My Account.
    async with _client("198.51.100.40") as again:
        assert (await _sign_in(again, owner.email)).status_code == 200
        owner.totp = pyotp.TOTP((await again.post("/api/auth/mfa/enrol")).json()["secret"])
        assert (await again.post("/api/auth/mfa/confirm", json={"code": owner.totp.now()})).status_code == 200
    # Its right code signs in; the refused answers were to the factor that is gone.
    assert (await _right_code_answers(owner, OLD, "198.51.100.41")).status_code == 200


@pytest.mark.parametrize("operation", ["reset-password", "mfa"])
async def test_admin_in_another_organization_clears_only_the_sign_in_budget(switch_accounts, second_tenant, operation):
    """A switched administrator acts on an account in the second organization. Sign-in counts live at resolution."""
    from app.api.auth import _EVERY_ADDRESS
    from app.core.bootstrap import create_account
    from app.core.tenancy import IDENTITY_RESOLUTION_TENANT_ID
    from app.models.schema import Account, AccountRole, AuthIdentity, LoginAttempt

    email = f"reset-{uuidlib.uuid4().hex}@example.com"
    address = "192.0.2.17"
    async with session_for_tenant(second_tenant) as other:
        owner, _ = await create_account(other, email=email, display_name=email, password=OLD, roles=("viewer",))
        other.add(
            AuthIdentity(
                account_id=owner.id,
                provider=mfa.PROVIDER,
                subject=owner.id,
                secret_encrypted=mfa.mint_secret(),
                confirmed_at=datetime.now(UTC),
            )
        )
        other.add(LoginAttempt(identifier=email, ip=_EVERY_ADDRESS, failure_count=1))
        await other.commit()
    try:
        async with session_for_tenant(IDENTITY_RESOLUTION_TENANT_ID) as counts:
            counts.add_all([LoginAttempt(identifier=email, ip=ip, failure_count=10) for ip in (_EVERY_ADDRESS, address)])
            await counts.commit()
        admin = await _signed_in(ADMIN)
        try:
            switched = await admin.post("/api/auth/switch-tenant", json={"tenantId": str(second_tenant)})
            assert switched.status_code == 200, switched.text
            admin.headers["X-CSRF-Token"] = admin.cookies["loon_csrf"]
            url = f"/api/accounts/{owner.id}/{operation}"
            result = await admin.delete(url) if operation == "mfa" else await admin.post(url, json={"newPassword": NEW})
            assert result.status_code == 204, result.text
        finally:
            await admin.aclose()
        assert await _attempt_rows(email) == {address}
        async with session_for_tenant(second_tenant) as other:
            assert (await other.scalars(select(LoginAttempt.ip).filter_by(identifier=email))).all() == [_EVERY_ADDRESS]
    finally:
        async with session_for_tenant(IDENTITY_RESOLUTION_TENANT_ID) as counts:
            await counts.execute(delete(LoginAttempt).filter_by(identifier=email))
            await counts.commit()
        async with session_for_tenant(second_tenant) as other:
            await other.execute(delete(LoginAttempt).filter_by(identifier=email))
            for model in (AuthIdentity, AccountRole):
                await other.execute(delete(model).filter_by(account_id=owner.id))
            await other.execute(delete(Account).filter_by(id=owner.id))
            await other.commit()
