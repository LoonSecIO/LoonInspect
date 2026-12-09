"""Account management answers a signed-in browser session only, on Postgres.

Token minting and password changes already refuse an API token, so that revoking a leaked token ends
what it can do (docs/auth-design.md §4.3). Every write under /api/accounts and the two-step sign-in
policy follow the same rule: an account a token created, a role it granted, a password it reset or a
factor it removed would outlive the token. The browser path keeps working, and an administrator's own
password changes on My Account, never through the administrative reset.
"""

from __future__ import annotations

import os
from uuid import uuid4

import httpx
import pyotp
import pytest
import pytest_asyncio
from sqlalchemy import select, update

from app.core.database import session_for_tenant
from app.core.tenancy import OPERATIONAL_TENANT_ID
from app.models.schema import Account, AccountRole, Tenant

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]
PASSWORD = "session-only-owner-password"
CHOSEN = "session-only-chosen-by-a-token"
SESSION_ONLY = "signed-in browser session"


def _client() -> httpx.AsyncClient:
    from app.main import app

    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://session-only.example.com")


def _bearer(token: str) -> httpx.AsyncClient:
    client = _client()
    client.headers["Authorization"] = f"Bearer {token}"
    return client


async def _sign_in(client: httpx.AsyncClient, email: str, password: str = PASSWORD) -> httpx.Response:
    answer = await client.post("/api/auth/login", json={"email": email, "password": password})
    client.headers["X-CSRF-Token"] = client.cookies.get("loon_csrf", "")
    return answer


async def _set_policy(word: str) -> None:
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        await db.execute(update(Tenant).where(Tenant.id == OPERATIONAL_TENANT_ID).values(mfa_required=word))
        await db.commit()


async def _exists(email: str) -> bool:
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        return (await db.execute(select(Account.id).where(Account.email == email))).scalar_one_or_none() is not None


@pytest_asyncio.fixture(loop_scope="session")
async def people(tenant_ready):
    """Two administrators and a viewer of this test's own, and two tokens the first administrator minted:
    one narrowed to `account:write`, one carrying every permission. Fresh per test, so a reset password in
    one test is not the next one's problem."""
    from app.core.bootstrap import create_account

    tag = uuid4().hex[:10]
    owner, other, viewer = (f"session-only-{who}-{tag}@example.com" for who in ("owner", "other", "viewer"))
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        ids = {}
        for email, role in ((owner, "admin"), (other, "admin"), (viewer, "viewer")):
            account, _ = await create_account(db, email=email, display_name=email, password=PASSWORD, roles=(role,))
            ids[email] = account.id
        await db.commit()
    await _set_policy("off")
    async with _client() as session:
        assert (await _sign_in(session, owner)).status_code == 200
        scoped = await session.post("/api/auth/tokens", json={"name": f"scoped-{tag}", "scopes": ["account:write"]})
        everything = await session.post("/api/auth/tokens", json={"name": f"everything-{tag}"})
        assert scoped.status_code == everything.status_code == 201
    yield {
        "tag": tag,
        "owner": owner,
        "other": other,
        "viewer": viewer,
        "ids": ids,
        "scoped": scoped.json()["token"],
        "scoped_id": scoped.json()["id"],
        "everything": everything.json()["token"],
    }
    await _set_policy("off")


async def test_the_token_still_reads_what_its_scope_allows(people):
    """The rule refuses writes, not the token: the scope narrows it as before, and reads still answer."""
    async with _bearer(people["scoped"]) as scoped:
        me = await scoped.get("/api/auth/me")
        assert me.status_code == 200 and me.json()["permissions"] == ["account:write"]
        assert (await scoped.get("/api/devices?pageSize=1")).status_code == 403
    async with _bearer(people["everything"]) as everything:
        assert (await everything.get("/api/accounts")).status_code == 200
        assert (await everything.get("/api/settings/mfa-policy")).status_code == 200


@pytest.mark.parametrize("token", ["scoped", "everything"])
async def test_no_token_creates_an_account_and_revoking_it_leaves_nothing_behind(people, token):
    made = f"session-only-made-{token}-{people['tag']}@example.com"
    body = {"email": made, "displayName": "made by a token", "password": CHOSEN, "roles": ["admin"]}
    async with _bearer(people[token]) as bearer:
        answer = await bearer.post("/api/accounts", json=body)
    assert answer.status_code == 403 and SESSION_ONLY in answer.json()["detail"], answer.text
    assert not await _exists(made)
    async with _client() as intruder:
        assert (await _sign_in(intruder, made, CHOSEN)).status_code == 401


async def test_no_token_grants_a_role_changes_a_status_or_resets_a_password(people):
    viewer_id, owner_id = people["ids"][people["viewer"]], people["ids"][people["owner"]]
    async with _bearer(people["everything"]) as bearer:
        for answer in (
            await bearer.patch(f"/api/accounts/{viewer_id}", json={"roles": ["admin"]}),
            await bearer.patch(f"/api/accounts/{viewer_id}", json={"status": "disabled"}),
            await bearer.patch(f"/api/accounts/{viewer_id}", json={"displayName": "renamed by a token"}),
            await bearer.post(f"/api/accounts/{owner_id}/reset-password", json={"newPassword": CHOSEN}),
            await bearer.post(f"/api/accounts/{viewer_id}/reset-password", json={"newPassword": CHOSEN}),
        ):
            assert answer.status_code == 403 and SESSION_ONLY in answer.json()["detail"], answer.text
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        viewer = await db.get(Account, viewer_id)
        roles = (await db.execute(select(AccountRole.role).where(AccountRole.account_id == viewer_id))).scalars().all()
        assert (viewer.status, viewer.display_name, roles) == ("active", people["viewer"], ["viewer"])
    async with _client() as owner, _client() as viewer:
        assert (await _sign_in(owner, people["owner"])).status_code == 200
        assert (await _sign_in(viewer, people["viewer"])).status_code == 200


async def test_no_token_turns_the_policy_off_or_removes_a_factor(people):
    async with _client() as other:
        await _sign_in(other, people["other"])
        totp = pyotp.TOTP((await other.post("/api/auth/mfa/enrol")).json()["secret"])
        assert (await other.post("/api/auth/mfa/confirm", json={"code": totp.now()})).status_code == 200
    await _set_policy("admins")
    async with _bearer(people["everything"]) as bearer:
        policy = await bearer.put("/api/settings/mfa-policy", json={"mfaRequired": "off"})
        removed = await bearer.delete(f"/api/accounts/{people['ids'][people['other']]}/mfa")
    assert policy.status_code == 403 and SESSION_ONLY in policy.json()["detail"], policy.text
    assert removed.status_code == 403 and SESSION_ONLY in removed.json()["detail"], removed.text
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        assert (await db.get(Tenant, OPERATIONAL_TENANT_ID)).mfa_required == "admins"
    async with _client() as other:
        # 202: the second step is still asked for; the password alone does not sign in.
        login = await other.post("/api/auth/login", json={"email": people["other"], "password": PASSWORD})
        assert login.status_code == 202, login.text


async def test_a_signed_in_administrator_still_manages_accounts_but_not_their_own_password(people):
    made = f"session-only-browser-{people['tag']}@example.com"
    owner_id, viewer_id = people["ids"][people["owner"]], people["ids"][people["viewer"]]
    async with _client() as owner:
        await _sign_in(owner, people["owner"])
        created = await owner.post("/api/accounts", json={"email": made, "displayName": "made", "password": CHOSEN})
        assert created.status_code == 201, created.text
        assert (await owner.patch(f"/api/accounts/{viewer_id}", json={"displayName": "renamed"})).status_code == 200
        reset = await owner.post(f"/api/accounts/{viewer_id}/reset-password", json={"newPassword": CHOSEN})
        assert reset.status_code == 204, reset.text
        own = await owner.post(f"/api/accounts/{owner_id}/reset-password", json={"newPassword": CHOSEN})
        assert own.status_code == 409 and "Change password on My Account" in own.json()["detail"], own.text
        assert (await owner.put("/api/settings/mfa-policy", json={"mfaRequired": "off"})).status_code == 200
    async with _client() as viewer, _client() as owner:
        assert (await _sign_in(viewer, people["viewer"], CHOSEN)).status_code == 200
        assert (await _sign_in(owner, people["owner"])).status_code == 200  # the refused self-reset changed nothing
