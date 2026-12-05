"""A destination's stored secret is only ever sent to the URL it was saved against, and a URL's
path and query are shown only to a role that may use stored credentials. Gated on RUN_DB_TESTS.
"""

from __future__ import annotations

import os
import uuid as uuidlib

import httpx
import pytest
import pytest_asyncio

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]

ADMIN = ("destination-move-admin@example.com", "destination-move-admin-password", "admin")
SAVED = "https://198.51.100.10/services/collector"
ELSEWHERE = "https://198.51.100.20/services/collector"
SECRET = "destination-move-stored-secret"


async def _signed_in(account: tuple[str, str, str]) -> httpx.AsyncClient:
    from sqlalchemy import select

    from app.core.bootstrap import bootstrap_tenants, create_account
    from app.core.database import init_db, session_for_tenant, unscoped_session
    from app.core.tenancy import OPERATIONAL_TENANT_ID
    from app.main import app
    from app.models.schema import Account

    email, password, role = account
    await init_db()
    async with unscoped_session() as db:
        await bootstrap_tenants(db)
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        if (await db.execute(select(Account).where(Account.email == email))).scalars().first() is None:
            await create_account(db, email=email, display_name=role, password=password, roles=(role,))
        await db.commit()

    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://move.example.com")
    response = await client.post("/api/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    client.headers["X-CSRF-Token"] = client.cookies.get("loon_csrf", "")
    return client


@pytest_asyncio.fixture(loop_scope="session")
async def admin():
    client = await _signed_in(ADMIN)
    yield client
    await client.aclose()


@pytest_asyncio.fixture(loop_scope="session")
async def destination(admin):
    created = await admin.post(
        "/api/destinations",
        json={
            "name": f"move {uuidlib.uuid4().hex[:8]}",
            "type": "generic_webhook",
            "url": SAVED,
            "authType": "bearer",
            "authSecret": SECRET,
            "enabled": False,
        },
    )
    assert created.status_code == 201, created.text
    yield created.json()
    await admin.delete(f"/api/destinations/{created.json()['id']}")


async def _row(destination_id: int):
    from app.core.database import session_for_tenant
    from app.core.tenancy import OPERATIONAL_TENANT_ID
    from app.models.schema import Destination

    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        return await db.get(Destination, destination_id)


@pytest.mark.parametrize("url", [ELSEWHERE, SAVED + "/another-tenant"])
async def test_a_stored_secret_does_not_follow_a_moved_url(admin, destination, url: str) -> None:
    moved = await admin.patch(f"/api/destinations/{destination['id']}", json={"url": url})
    assert moved.status_code == 422
    assert "re-entering its authSecret" in moved.json()["detail"]
    row = await _row(destination["id"])
    assert (row.url, row.auth_secret_encrypted) == (SAVED, SECRET)


async def test_resending_the_same_url_or_the_secret_is_accepted(admin, destination) -> None:
    path = f"/api/destinations/{destination['id']}"
    assert (await admin.patch(path, json={"url": SAVED, "name": destination["name"]})).status_code == 200
    assert (await admin.patch(path, json={"url": ELSEWHERE, "authSecret": "typed-again"})).status_code == 200
    row = await _row(destination["id"])
    assert (row.url, row.auth_secret_encrypted) == (ELSEWHERE, "typed-again")


async def test_moving_to_no_authentication_drops_the_stored_secret(admin, destination) -> None:
    moved = await admin.patch(f"/api/destinations/{destination['id']}", json={"url": ELSEWHERE, "authType": "none"})
    assert moved.status_code == 200, moved.text
    assert moved.json()["hasSecret"] is False
    assert (await _row(destination["id"])).auth_secret_encrypted is None
