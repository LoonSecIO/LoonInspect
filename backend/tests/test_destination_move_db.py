"""A destination's stored secret is only ever sent to the URL it was saved against, and a URL's
path and query are shown only to a role that may use stored credentials. Gated on RUN_DB_TESTS.
"""

from __future__ import annotations

import asyncio
import os
import uuid as uuidlib
from types import SimpleNamespace

import httpx
import pytest
import pytest_asyncio

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]

ADMIN = ("destination-move-admin@example.com", "destination-move-admin-password", "admin")
AUDITOR = ("destination-move-auditor@example.com", "destination-move-auditor-password", "auditor")
ANALYST = ("destination-move-analyst@example.com", "destination-move-analyst-password", "analyst")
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


@pytest.mark.parametrize("account", [AUDITOR, ANALYST], ids=["auditor", "analyst"])
async def test_a_credential_in_the_url_is_shown_to_admins_only(admin, account) -> None:
    from app.core.audit import audit_path_for
    from app.core.tenancy import OPERATIONAL_TENANT_ID

    marker = uuidlib.uuid4().hex
    url = f"https://198.51.100.30/ingest/path-{marker}?token=query-{marker}"
    created = await admin.post(
        "/api/destinations",
        json={"name": f"url {marker[:8]}", "type": "generic_webhook", "url": url, "authType": "none", "enabled": False},
    )
    assert created.status_code == 201, created.text
    destination_id = created.json()["id"]
    reader = await _signed_in(account)
    try:
        assert created.json()["url"] == url
        listed = await reader.get("/api/destinations")
        assert marker not in listed.text
        assert next(d for d in listed.json() if d["id"] == destination_id)["url"] == "https://198.51.100.30/…"

        echoed = await admin.patch(f"/api/destinations/{destination_id}", json={"url": "https://198.51.100.30/…"})
        assert echoed.status_code == 422
        assert (await _row(destination_id)).url == url
        assert marker not in audit_path_for(str(OPERATIONAL_TENANT_ID)).read_text()
    finally:
        await reader.aclose()
        await admin.delete(f"/api/destinations/{destination_id}")


# --- Two edits sent together ------------------------------------------------------------------

DESTINATION_MOVE_REFUSED = (
    "Changing this destination's URL requires re-entering its authSecret. The stored secret is "
    "only ever sent to the URL it was saved against."
)


@pytest.fixture
def held_lookup(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """The one await between `update_destination` reading the row and writing it: the check
    of the URL being saved. An edit whose check names `held.url` waits there for `held.go`,
    then is checked as ever (the URLs here are address literals, so nothing is resolved)."""
    from app.api import destinations

    check = destinations.refuse_destination_resolution
    held = SimpleNamespace(url=None, waiting=asyncio.Event(), go=asyncio.Event())

    async def held_check(url: str) -> None:
        if url == held.url:
            held.waiting.set()
            await held.go.wait()
        await check(url)

    monkeypatch.setattr(destinations, "refuse_destination_resolution", held_check)
    return held


async def _first_held_then_second(held: SimpleNamespace, first, second):
    """Send `first`, let it reach its held check, send `second`, give it the time it would
    need to finish on its own, then let both finish."""
    first_task = asyncio.create_task(first)
    await asyncio.wait_for(held.waiting.wait(), 5)
    second_task = asyncio.create_task(second)
    await asyncio.wait({second_task}, timeout=0.5)
    held.go.set()
    return await asyncio.gather(first_task, second_task)


@pytest_asyncio.fixture(loop_scope="session")
async def unauthenticated(admin):
    """A destination at SAVED that holds no secret yet."""
    created = await admin.post(
        "/api/destinations",
        json={
            "name": f"race {uuidlib.uuid4().hex[:8]}",
            "type": "generic_webhook",
            "url": SAVED,
            "authType": "none",
            "enabled": False,
        },
    )
    assert created.status_code == 201, created.text
    yield created.json()
    await admin.delete(f"/api/destinations/{created.json()['id']}")


def _secured(destination: dict) -> dict:
    """What the edit form sends to give a destination authentication: every field, URL unchanged."""
    return {"name": destination["name"], "url": SAVED, "authType": "bearer", "authSecret": SECRET, "enabled": False}


async def test_a_secret_added_while_a_move_is_in_flight_stays_with_its_url(admin, unauthenticated, held_lookup) -> None:
    """SECURITY: a move of a destination with no secret passes, and judged on an unlocked
    read it could wait on its URL check while another edit gave the destination a secret,
    then write only its URL: the new secret went to the moved URL. Locked from the read to
    the commit, the edit adding the secret waits for the move and lands on the moved row."""
    path = f"/api/destinations/{unauthenticated['id']}"
    held_lookup.url = ELSEWHERE
    moved, secured = await _first_held_then_second(
        held_lookup, admin.patch(path, json={"url": ELSEWHERE}), admin.patch(path, json=_secured(unauthenticated))
    )
    assert (moved.status_code, secured.status_code) == (200, 200), (moved.text, secured.text)
    row = await _row(unauthenticated["id"])
    assert (row.url, row.auth_type, row.auth_secret_encrypted) == (SAVED, "bearer", SECRET)


async def test_a_move_sent_while_a_secret_is_being_added_is_judged_on_the_secured_row(
    admin, unauthenticated, held_lookup
) -> None:
    """SECURITY: the other order. The edit adding the secret is in flight when the move
    arrives; on an unlocked read the move committed first and the secret then landed on the
    moved row. Locked, the move is judged on the row the edit left, and there it moves a
    secret it does not carry: refused in the words every such move gets."""
    path = f"/api/destinations/{unauthenticated['id']}"
    held_lookup.url = SAVED
    secured, moved = await _first_held_then_second(
        held_lookup, admin.patch(path, json=_secured(unauthenticated)), admin.patch(path, json={"url": ELSEWHERE})
    )
    assert secured.status_code == 200, secured.text
    assert moved.status_code == 422, moved.text
    assert moved.json()["detail"] == DESTINATION_MOVE_REFUSED
    row = await _row(unauthenticated["id"])
    assert (row.url, row.auth_type, row.auth_secret_encrypted) == (SAVED, "bearer", SECRET)
