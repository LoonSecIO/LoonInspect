"""The inventory count behind patch-delay scaling stays behind its permission and its tenant (#614, #1124).

The Vulnerabilities page multiplies its model by the number of Macs that have the chosen app, read from
`GET /api/applications` under the device filter. The page hides that step from a reader without device
read; this holds the server to the same rule, on both routes that count installs under a device filter,
and holds the count itself: one Mac is one Mac however many versions it reports, and a filter that names
another organization's connection counts nothing.

Every role grants app read and device read together, so only a token narrowed to one of them can be
without the other. That is the caller these tests mint.
"""

from __future__ import annotations

import json
import os
from contextlib import asynccontextmanager

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import delete

from app.main import app
from tests.patch_plan_fixtures import ALPHA, accounts, admin, github, inventory  # noqa: F401
from tests.test_tenancy_sweep import two_tenant_rows

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="requires a disposable PostgreSQL database"),
    pytest.mark.asyncio(loop_scope="session"),
]

REFUSAL = "Device read permission is required to filter applications by device."
COUNTED = ("/api/applications", "/api/catalog")


async def _token(admin, *scopes: str) -> dict[str, str]:  # noqa: F811
    body = {"name": "inventory scope gate", "scopes": list(scopes), "expiresInDays": 1}
    minted = await admin.post("/api/auth/tokens", json=body)
    assert minted.status_code == 201, minted.text
    return {"Authorization": f"Bearer {minted.json()['token']}"}


def _recent(connection_id: int) -> str:
    """The page's seven-day shortcut, as a device filter on one connection."""
    return json.dumps({"connectionId": connection_id, "rules": [{"field": "contact", "operator": "within", "value": "7"}]})


@pytest.mark.parametrize("path", COUNTED)
async def test_counting_installs_under_a_device_filter_needs_device_read(inventory, admin, path):  # noqa: F811
    source, _, _ = inventory
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://policy.example.com") as client:
        apps_only = await _token(admin, "app:read")
        # The token reads the list. What it may not do is narrow the list by device.
        assert (await client.get(path, headers=apps_only)).status_code == 200
        # Refused before the filter is read: a filter that would not parse gets the same answer.
        for device_filter in (_recent(source), json.dumps({"rules": []}), "{}", "not a filter"):
            refused = await client.get(path, params={"deviceScope": device_filter}, headers=apps_only)
            assert (refused.status_code, refused.json()["detail"]) == (403, REFUSAL), device_filter
        both = await _token(admin, "app:read", "device:read")
        allowed = await client.get(path, params={"deviceScope": _recent(source)}, headers=both)
        assert allowed.status_code == 200, allowed.text
        assert (await client.get(path, params={"deviceScope": "not a filter"}, headers=both)).status_code == 422
        # Device read alone does not reach either route.
        devices_only = await _token(admin, "device:read")
        assert (await client.get(path, params={"deviceScope": _recent(source)}, headers=devices_only)).status_code == 403


async def test_a_mac_that_reports_two_versions_of_an_app_is_one_mac(inventory, admin):  # noqa: F811
    """The fixture's one recently seen Mac reports Alpha 1.0 and Alpha 2.0. Scaling multiplies by Macs."""
    source, app_hash, _ = inventory
    # As the page asks: the device filter, and the bundle identifier as the search.
    response = await admin.get("/api/applications", params={"deviceScope": _recent(source), "q": ALPHA})
    assert response.status_code == 200, response.text
    found = {row["appHash"]: row for row in response.json()["items"]}
    assert {row["bundleId"] for row in found.values()} == {ALPHA}
    alpha = found[app_hash]
    assert (alpha["name"], alpha["deviceCount"], alpha["versionCount"]) == ("Alpha", 1, 2)
    # Without the contact rule the Mac last seen 90 days ago and the one never seen count too, once each.
    everyone = await admin.get("/api/applications", params={"deviceScope": json.dumps({"connectionId": source}), "q": ALPHA})
    alpha = next(row for row in everyone.json()["items"] if row["appHash"] == app_hash)
    assert (alpha["deviceCount"], alpha["versionCount"]) == (3, 3)


# --- another organization's connection ------------------------------------------------------------


@pytest_asyncio.fixture(scope="module", loop_scope="session")
async def tenants():
    """The tenancy sweep's two organizations: one connection, one Mac and one app in each."""
    return await two_tenant_rows(outbox_events=False)


@asynccontextmanager
async def _signed_in_to(tenant: dict):
    """A session minted in `tenant` for its admin, since the login form reads one organization only.
    The session is removed again afterwards."""
    from app.core.auth import create_session
    from app.core.database import session_for_tenant
    from app.models.schema import Account, UserSession

    async with session_for_tenant(tenant["tenant_id"]) as db:
        session, raw = await create_session(db, await db.get(Account, tenant["account_id"]), identity_id=None)
        minted, cookies, headers = session.id, {"loon_session": raw}, {"X-CSRF-Token": session.csrf_token}
        await db.commit()
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(
            transport=transport, base_url="https://sweep.example.com", cookies=cookies, headers=headers
        ) as client:
            yield client
    finally:
        async with session_for_tenant(tenant["tenant_id"]) as db:
            await db.execute(delete(UserSession).where(UserSession.id == minted))
            await db.commit()


async def _listed(client: httpx.AsyncClient, **query) -> dict:
    response = await client.get("/api/applications", params=query)
    assert response.status_code == 200, response.text
    return response.json()


async def test_a_device_filter_naming_another_tenants_connection_counts_nothing(tenants):
    first, second = tenants["t1"], tenants["t2"]
    assert first["connection_id"] != second["connection_id"]
    theirs = json.dumps({"connectionId": second["connection_id"]})
    # To its own organization the filter lists that organization's app, on its one Mac.
    async with _signed_in_to(second) as owner:
        listed = await _listed(owner, deviceScope=theirs, q="com.t")
        assert [(row["bundleId"], row["deviceCount"]) for row in listed["items"]] == [("com.t2.app", 1)]
    async with _signed_in_to(first) as client:
        mine = await _listed(client, deviceScope=json.dumps({"connectionId": first["connection_id"]}), q="com.t")
        assert [(row["bundleId"], row["deviceCount"]) for row in mine["items"]] == [("com.t1.app", 1)]
        # The same filter from the other organization lists nothing, searched or not, and has nothing to page through.
        for query in ({"q": "com.t"}, {"q": "com.t2.app"}, {}):
            answer = await _listed(client, deviceScope=theirs, **query)
            assert (answer["items"], answer["total"]) == ([], 0), query
