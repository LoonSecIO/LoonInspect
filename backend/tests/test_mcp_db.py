"""The actual MCP protocol enforces scoped credentials, live revocation, consent, and Postgres tenant isolation."""

from __future__ import annotations

import asyncio
import json
import os
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from mcp.types import LATEST_PROTOCOL_VERSION
from sqlalchemy import delete, select, text, update

from app.core.permissions import Permission
from app.core.tenancy import OPERATIONAL_TENANT_ID
from app.mcp.policy import MCP_ACCESS_FLAG
from tests.patch_plan_fixtures import accounts, admin, flag_on, github, inventory  # noqa: F401

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]

READ_SCOPES = [
    Permission.MCP_CONNECT.value,
    Permission.DEVICE_READ.value,
    Permission.APP_READ.value,
    Permission.VULN_READ.value,
    Permission.CONNECTION_READ.value,
    Permission.SYSTEM_READ.value,
    Permission.DESTINATION_READ.value,
    Permission.AUDIT_READ.value,
]
BASE_URL = "https://127.0.0.1:8000"
CLASSIC_PROTOCOL = "2025-11-25"


async def _raw_token(tenant_id, account_id, *, scopes=None, expires=True):
    from app.core.database import session_for_tenant
    from app.core.security import hash_token
    from app.core.tokens import generate_token
    from app.models.schema import ApiToken, ApiTokenTenant

    minted = generate_token()
    async with session_for_tenant(tenant_id) as db:
        db.add(
            ApiToken(
                id=minted.token_id,
                account_id=account_id,
                name="MCP database test",
                token_hash=hash_token(minted.secret),
                scopes=READ_SCOPES if scopes is None else scopes,
                expires_at=datetime.now(UTC) + timedelta(days=1) if expires else None,
            )
        )
        await db.flush()
        db.add(ApiTokenTenant(token_hash=hash_token(minted.secret), tenant_id=tenant_id))
        await db.commit()
    return {"id": minted.token_id, "token": minted.raw}


async def _mint(browser, *, scopes=None, expires=1, tenant_id=OPERATIONAL_TENANT_ID):
    response = await browser.post(
        "/api/auth/tokens",
        json={"name": "MCP database test", "scopes": READ_SCOPES if scopes is None else scopes, "expiresInDays": expires},
        headers={"X-Expected-Tenant-ID": str(tenant_id)},
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _rpc(client, token, method, params=None, *, protocol=CLASSIC_PROTOCOL):
    parameters = dict(params or {})
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": protocol,
    }
    if protocol == LATEST_PROTOCOL_VERSION:
        parameters["_meta"] = {
            "io.modelcontextprotocol/protocolVersion": protocol,
            "io.modelcontextprotocol/clientCapabilities": {},
        }
        headers["Mcp-Method"] = method
        if method == "tools/call":
            headers["Mcp-Name"] = parameters["name"]
    return await client.post(
        "/mcp",
        headers=headers,
        json={"jsonrpc": "2.0", "id": uuid4().hex, "method": method, "params": parameters},
    )


async def _call(client, token, name, arguments=None):
    response = await _rpc(client, token, "tools/call", {"name": name, "arguments": arguments or {}})
    assert response.status_code == 200, response.text
    payload = response.json()
    assert "result" in payload, payload
    return payload["result"]


async def _flag(tenant_id, key, enabled):
    from app.core.database import session_for_tenant
    from app.models.schema import FeatureFlag

    async with session_for_tenant(tenant_id) as db:
        row = await db.get(FeatureFlag, (tenant_id, key))
        if row is None:
            db.add(FeatureFlag(key=key, enabled=enabled))
        else:
            row.enabled = enabled
        await db.commit()


@pytest_asyncio.fixture(scope="module", loop_scope="session")
async def mcp_env(tenant_ready):
    from app.core.bootstrap import create_account
    from app.core.database import session_for_tenant, unscoped_session
    from app.main import app
    from app.models.schema import Account, ApiToken, Device, FeatureFlag, LoginAttempt, ShareLog, Tenant, UserSession

    suffix = uuid4().hex[:12]
    other_id = uuid4()
    password = f"mcp-test-password-{suffix}"
    email = f"mcp-test-{suffix}@example.com"
    saved_flags = {}
    account_ids = {}
    device_ids = {}
    async with unscoped_session() as db:
        role = (await db.execute(text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user"))).one()
        assert not role.rolsuper and not role.rolbypassrls, "MCP isolation must be tested with RLS enforced."
        db.add(Tenant(id=other_id, slug=f"mcp-test-{suffix}", name="MCP second tenant", kind="operational"))
        await db.commit()
    for tenant_id in (OPERATIONAL_TENANT_ID, other_id):
        async with session_for_tenant(tenant_id) as db:
            account, _ = await create_account(
                db,
                email=email if tenant_id == OPERATIONAL_TENANT_ID else f"mcp-other-{suffix}@example.com",
                display_name="MCP test operator",
                password=password,
                roles=("admin",),
            )
            account_ids[tenant_id] = account.id
            device = Device(
                mdm_provider="jamf",
                external_id=f"mcp-{suffix}",
                serial_number=f"mcp-serial-{tenant_id.hex[:4]}-{suffix}",
                hostname=f"mcp-private-{suffix}-{'home' if tenant_id == OPERATIONAL_TENANT_ID else 'other'}",
                platform="macos",
            )
            db.add(device)
            await db.flush()
            device_ids[tenant_id] = device.id
            for key in ("ai_features", MCP_ACCESS_FLAG):
                flag = await db.get(FeatureFlag, (tenant_id, key))
                saved_flags[(tenant_id, key)] = flag.enabled if flag else None
                if flag is None:
                    db.add(FeatureFlag(key=key, enabled=True))
                else:
                    flag.enabled = True
            await db.commit()

    browser = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=BASE_URL)
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=BASE_URL)
    ready, stopped = asyncio.Event(), asyncio.Event()

    async def serve():
        # AnyIO's task-group cancel scope must enter and leave in one task. Pytest's
        # async-generator fixture setup and teardown run in different tasks.
        async with app.state.mcp.lifespan():
            ready.set()
            await stopped.wait()

    serving = asyncio.create_task(serve())
    try:
        login = await browser.post("/api/auth/login", json={"email": email, "password": password})
        assert login.status_code == 200, login.text
        browser.headers["X-CSRF-Token"] = browser.cookies.get("loon_csrf", "")
        await asyncio.wait_for(ready.wait(), timeout=5)
        yield {
            "app": app,
            "browser": browser,
            "client": client,
            "other": other_id,
            "accounts": account_ids,
            "devices": device_ids,
            "prefix": f"mcp-private-{suffix}",
        }
    finally:
        stopped.set()
        await serving
        await browser.aclose()
        await client.aclose()
        for tenant_id in (OPERATIONAL_TENANT_ID, other_id):
            async with session_for_tenant(tenant_id) as db:
                token_ids = (await db.scalars(select(ApiToken.id).where(ApiToken.account_id == account_ids[tenant_id]))).all()
                await db.execute(delete(ShareLog).where(ShareLog.endpoint.in_([f"mcp-client:{token}" for token in token_ids])))
                await db.execute(delete(ApiToken).where(ApiToken.account_id == account_ids[tenant_id]))
                await db.execute(delete(UserSession).where(UserSession.account_id == account_ids[tenant_id]))
                await db.execute(delete(Device).where(Device.id == device_ids[tenant_id]))
                account = await db.get(Account, account_ids[tenant_id])
                await db.delete(account)
                await db.execute(delete(LoginAttempt).where(LoginAttempt.identifier == email))
                for key in ("ai_features", MCP_ACCESS_FLAG):
                    old = saved_flags[(tenant_id, key)]
                    if old is None:
                        await db.execute(delete(FeatureFlag).where(FeatureFlag.key == key))
                    else:
                        await db.execute(update(FeatureFlag).where(FeatureFlag.key == key).values(enabled=old))
                await db.commit()
        async with unscoped_session() as db:
            await db.execute(delete(Tenant).where(Tenant.id == other_id))
            await db.commit()


async def test_protocol_initialize_list_and_fleet_read(mcp_env):
    token = await _mint(mcp_env["browser"])
    initialized = await _rpc(
        mcp_env["client"],
        token["token"],
        "initialize",
        {"protocolVersion": CLASSIC_PROTOCOL, "capabilities": {}, "clientInfo": {"name": "MCP test", "version": "1"}},
    )
    assert initialized.status_code == 200, initialized.text
    assert initialized.json()["result"]["serverInfo"]["name"] == "LoonInspect"
    listed = await _rpc(mcp_env["client"], token["token"], "tools/list")
    assert listed.status_code == 200, listed.text
    tools = {tool["name"]: tool for tool in listed.json()["result"]["tools"]}
    assert {"list_devices", "get_vulnerability", "get_evidence_report", "get_run"} <= set(tools)
    assert "start_inventory_sync" not in tools
    assert tools["list_devices"]["annotations"]["readOnlyHint"] is True
    result = await _call(mcp_env["client"], token["token"], "list_devices", {"q": mcp_env["prefix"]})
    assert result.get("isError") is not True, result
    structured = result["structuredContent"]
    assert structured["organizationId"] == str(OPERATIONAL_TENANT_ID)
    assert [row["id"] for row in structured["data"]["items"]] == [mcp_env["devices"][OPERATIONAL_TENANT_ID]]
    assert structured["data"]["corpusAsOf"] is None


async def test_current_stateless_protocol_uses_the_same_authenticated_fleet_path(mcp_env):
    token = await _mint(mcp_env["browser"])
    response = await _rpc(
        mcp_env["client"],
        token["token"],
        "tools/call",
        {"name": "list_devices", "arguments": {"q": mcp_env["prefix"]}},
        protocol=LATEST_PROTOCOL_VERSION,
    )
    assert response.status_code == 200, response.text
    result = response.json()["result"]
    assert result.get("isError") is not True, result
    assert result["structuredContent"]["organizationId"] == str(OPERATIONAL_TENANT_ID)


async def test_read_grant_cannot_execute_writes_or_create_credentials(mcp_env):
    token = await _mint(mcp_env["browser"])
    for name, arguments in (
        ("start_inventory_sync", {"connection_id": 1}),
        ("refresh_patch_catalog", {}),
        ("create_api_token", {"name": "replacement"}),
    ):
        result = await _call(mcp_env["client"], token["token"], name, arguments)
        assert result["isError"] is True
        assert "unavailable" in result["structuredContent"]["error"]
    response = await mcp_env["client"].post(
        "/api/auth/tokens",
        headers={"Authorization": f"Bearer {token['token']}"},
        json={"name": "replacement"},
    )
    assert response.status_code == 403


async def test_authorized_sync_returns_before_worker_and_duplicate_request_joins_run(mcp_env, monkeypatch):
    from app.api import connections
    from app.core.database import session_for_tenant
    from app.core.runs import finish
    from app.models.schema import MdmConnection, MdmSyncState, Run, RunLogLine

    release, worker_done = asyncio.Event(), asyncio.Event()

    async def held_worker(connection_id, actor, tenant_id, job_id):
        try:
            await release.wait()
            async with session_for_tenant(tenant_id) as db:
                run = await db.get(Run, job_id)
                await finish(db, run, ok=True)
        finally:
            worker_done.set()

    monkeypatch.setattr(connections, "_run_connection_sync", held_worker)
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        connection = MdmConnection(name="MCP synthetic sync", provider="jamf", base_url="https://example.invalid", is_active=True)
        db.add(connection)
        await db.commit()
        connection_id = connection.id
    try:
        token = await _mint(mcp_env["browser"], scopes=[*READ_SCOPES, Permission.DEVICE_SYNC.value])
        first = await asyncio.wait_for(
            _call(mcp_env["client"], token["token"], "start_inventory_sync", {"connection_id": connection_id}), timeout=3
        )
        assert first.get("isError") is not True, first
        assert first["structuredContent"]["data"]["started"] is True
        assert not worker_done.is_set(), "The MCP response must not wait for Starlette's background worker."
        second = await _call(mcp_env["client"], token["token"], "start_inventory_sync", {"connection_id": connection_id})
        assert second.get("isError") is not True, second
        assert second["structuredContent"]["data"]["started"] is False
        job_id = first["structuredContent"]["data"]["jobId"]
        assert second["structuredContent"]["data"]["jobId"] == job_id
        release.set()
        await asyncio.wait_for(worker_done.wait(), timeout=3)
        result = await _call(mcp_env["client"], token["token"], "get_run", {"job_id": job_id})
        assert result["structuredContent"]["data"]["status"] == "succeeded"
    finally:
        release.set()
        # If the request reached its worker, let it close the same row cleanup removes.
        if mcp_env["app"].state.mcp.dispatcher.tasks:
            await asyncio.wait_for(worker_done.wait(), timeout=3)
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
            runs = select(Run.id).where(Run.mdm_connection_id == connection_id)
            await db.execute(delete(RunLogLine).where(RunLogLine.run_id.in_(runs)))
            await db.execute(delete(Run).where(Run.mdm_connection_id == connection_id))
            await db.execute(delete(MdmSyncState).where(MdmSyncState.mdm_connection_id == connection_id))
            await db.execute(delete(MdmConnection).where(MdmConnection.id == connection_id))
            await db.commit()


async def test_mcp_credentials_cannot_bypass_gates_with_rest_or_forged_dispatch_headers(mcp_env):
    token = await _mint(mcp_env["browser"])
    for extra in ({}, {"looninspect.mcp_dispatch": "true", "X-LoonInspect-MCP-Dispatch": "true"}):
        response = await mcp_env["client"].get(
            "/api/devices",
            headers={"Authorization": f"Bearer {token['token']}", **extra},
            params={"q": mcp_env["prefix"]},
        )
        assert response.status_code == 403
        assert "only be used through the MCP endpoint" in response.json()["detail"]
        assert mcp_env["prefix"] not in response.text


async def test_nonloopback_plain_http_is_refused_even_with_forged_forwarding_headers(mcp_env):
    token = await _mint(mcp_env["browser"])
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=mcp_env["app"], client=("198.51.100.20", 41000)),
        base_url="http://127.0.0.1:8000",
        headers={"X-Forwarded-Proto": "https", "X-Forwarded-For": "127.0.0.1"},
    ) as remote:
        response = await _rpc(remote, token["token"], "tools/list")
    assert response.status_code == 400
    assert "require HTTPS" in response.json()["detail"]


async def test_each_token_is_bound_to_its_own_tenant_and_ids_do_not_cross(mcp_env):
    home = await _mint(mcp_env["browser"])
    other_id = mcp_env["other"]
    other = await _raw_token(other_id, mcp_env["accounts"][other_id])
    for grant, tenant_id, forbidden in (
        (home, OPERATIONAL_TENANT_ID, other_id),
        (other, other_id, OPERATIONAL_TENANT_ID),
    ):
        result = await _call(mcp_env["client"], grant["token"], "list_devices", {"q": mcp_env["prefix"]})
        assert result.get("isError") is not True, result
        assert result["structuredContent"]["organizationId"] == str(tenant_id)
        assert [row["id"] for row in result["structuredContent"]["data"]["items"]] == [mcp_env["devices"][tenant_id]]
        missing = await _call(mcp_env["client"], grant["token"], "get_device", {"device_id": mcp_env["devices"][forbidden]})
        assert missing["isError"] is True
        assert "not found in this organization" in missing["structuredContent"]["error"]
        assert mcp_env["prefix"] not in json.dumps(missing)


async def test_browser_revocation_invalidates_next_mcp_request(mcp_env):
    token = await _mint(mcp_env["browser"])
    assert (await _rpc(mcp_env["client"], token["token"], "tools/list")).status_code == 200
    revoked = await mcp_env["browser"].delete(
        f"/api/auth/tokens/{token['id']}", headers={"X-Expected-Tenant-ID": str(OPERATIONAL_TENANT_ID)}
    )
    assert revoked.status_code == 204, revoked.text
    refused = await _rpc(mcp_env["client"], token["token"], "tools/list")
    assert refused.status_code == 401
    assert "revoked" in refused.json()["detail"]


async def test_owner_demotion_and_disabling_apply_without_reconnecting(mcp_env):
    from app.core.database import session_for_tenant
    from app.models.schema import Account, AccountRole

    token = await _mint(mcp_env["browser"])
    account_id = mcp_env["accounts"][OPERATIONAL_TENANT_ID]
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        await db.execute(delete(AccountRole).where(AccountRole.account_id == account_id))
        db.add(AccountRole(account_id=account_id, role="viewer", source="manual"))
        await db.commit()
    try:
        assert (await _rpc(mcp_env["client"], token["token"], "tools/list")).status_code == 403
    finally:
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
            await db.execute(delete(AccountRole).where(AccountRole.account_id == account_id))
            db.add(AccountRole(account_id=account_id, role="admin", source="manual"))
            await db.execute(update(Account).where(Account.id == account_id).values(status="disabled"))
            await db.commit()
    try:
        assert (await _rpc(mcp_env["client"], token["token"], "tools/list")).status_code == 401
    finally:
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
            await db.execute(update(Account).where(Account.id == account_id).values(status="active"))
            await db.commit()


@pytest.mark.parametrize(("scopes", "expires"), [([], True), (["device:read"], True), (READ_SCOPES, False)])
async def test_ordinary_inherited_or_unexpiring_tokens_are_not_mcp_grants(mcp_env, scopes, expires):
    token = await _raw_token(OPERATIONAL_TENANT_ID, mcp_env["accounts"][OPERATIONAL_TENANT_ID], scopes=scopes, expires=expires)
    response = await _rpc(mcp_env["client"], token["token"], "tools/list")
    assert response.status_code == 403
    assert "not an MCP grant" in response.json()["detail"]


async def test_expired_token_is_rejected_before_protocol_dispatch(mcp_env):
    from app.core.database import session_for_tenant
    from app.models.schema import ApiToken

    token = await _mint(mcp_env["browser"])
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        await db.execute(
            update(ApiToken).where(ApiToken.id == token["id"]).values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
        await db.commit()
    assert (await _rpc(mcp_env["client"], token["token"], "tools/list")).status_code == 401


@pytest.mark.parametrize("key", ["ai_features", MCP_ACCESS_FLAG])
async def test_disabling_either_gate_refuses_existing_grants(mcp_env, key):
    token = await _mint(mcp_env["browser"])
    assert (await _rpc(mcp_env["client"], token["token"], "tools/list")).status_code == 200
    await _flag(OPERATIONAL_TENANT_ID, key, False)
    try:
        response = await _rpc(mcp_env["client"], token["token"], "tools/list")
        assert response.status_code == 403
        assert "off" in response.json()["detail"]
    finally:
        await _flag(OPERATIONAL_TENANT_ID, key, True)


async def test_successful_result_logs_fields_without_raw_inventory_or_search(mcp_env):
    from app.core.database import session_for_tenant
    from app.models.schema import ShareLog

    token = await _mint(mcp_env["browser"])
    result = await _call(mcp_env["client"], token["token"], "list_devices", {"q": mcp_env["prefix"]})
    assert result.get("isError") is not True, result
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        rows = (await db.scalars(select(ShareLog).where(ShareLog.endpoint == f"mcp-client:{token['id']}"))).all()
        assert len(rows) == 1
        disclosure = rows[0].payload
        assert disclosure["feature"] == "mcp.list_devices"
        assert "serial numbers" in disclosure["fields"]
        assert disclosure["model"] is None
        serialized = json.dumps(disclosure)
        assert mcp_env["prefix"] not in serialized
        assert token["token"] not in serialized
        assert "mcp-serial-" not in serialized


async def test_a_mac_never_read_is_not_reported_for_filevault_and_never_off(mcp_env):
    """The environment's Mac has no inventory on record. Each call is one disclosure, though a list of
    the Macs that are off is two reads."""
    from app.core.database import session_for_tenant
    from app.models.schema import ShareLog

    token = await _mint(mcp_env["browser"])
    client, raw, mine = mcp_env["client"], token["token"], {"q": mcp_env["prefix"]}
    for state in ("off", "on"):
        listed = await _call(client, raw, "list_devices", {**mine, "filevault": state})
        assert listed.get("isError") is not True, listed
        data = listed["structuredContent"]["data"]
        assert (data["items"], data["total"], data["fileVaultNotReported"]) == ([], 0, 1), state
    missing = await _call(client, raw, "list_devices", {**mine, "filevault": "not_reported"})
    assert [row["id"] for row in missing["structuredContent"]["data"]["items"]] == [mcp_env["devices"][OPERATIONAL_TENANT_ID]]
    refused = await _call(client, raw, "list_devices", {**mine, "filevault": "off", "include_departed": True})
    assert refused["isError"] is True

    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        rows = (await db.scalars(select(ShareLog).where(ShareLog.endpoint == f"mcp-client:{token['id']}"))).all()
    assert [row.payload["feature"] for row in rows] == ["mcp.list_devices"] * 3
    assert all("FileVault state" in row.payload["fields"] and mcp_env["prefix"] not in json.dumps(row.payload) for row in rows)


async def test_a_mac_is_read_by_its_name_and_a_name_two_macs_share_is_refused(mcp_env):
    from app.core.database import session_for_tenant
    from app.models.schema import Device, ShareLog

    token = await _mint(mcp_env["browser"])
    client, raw, prefix = mcp_env["client"], token["token"], mcp_env["prefix"]
    home = mcp_env["devices"][OPERATIONAL_TENANT_ID]
    by_id = await _call(client, raw, "get_device", {"device_id": home})
    by_name = await _call(client, raw, "get_device", {"name": f"{prefix}-HOME"})
    assert by_name.get("isError") is not True, by_name
    assert by_name["structuredContent"]["data"] == by_id["structuredContent"]["data"]
    # The other organization's Mac is not found by its name, and the refusal says so in this one's words.
    other = await _call(client, raw, "get_device", {"name": f"{prefix}-other"})
    assert other["isError"] is True
    assert other["structuredContent"]["error"].startswith("No current Mac has this hostname or serial number.")

    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        twin = Device(
            mdm_provider="jamf",
            external_id=f"{prefix}-twin",
            serial_number=f"mcp-serial-twin-{prefix}",
            hostname=f"{prefix}-home",
            platform="macos",
        )
        db.add(twin)
        await db.commit()
        twin_id = twin.id
    try:
        shared = await _call(client, raw, "get_device", {"name": f"{prefix}-home"})
        assert shared["isError"] is True
        assert shared["structuredContent"]["error"].startswith("More than one current Mac has this hostname or serial number.")
        assert prefix not in json.dumps(shared) and str(twin_id) not in shared["structuredContent"]["error"]
        # By its serial number the twin is still one Mac.
        serial = await _call(client, raw, "get_device", {"name": f"MCP-SERIAL-TWIN-{prefix}"})
        assert serial["structuredContent"]["data"]["id"] == twin_id
    finally:
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
            await db.execute(delete(Device).where(Device.id == twin_id))
            await db.commit()

    # Only the answers are disclosures: two by name and one by ID, each as get_device's own categories.
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        rows = (await db.scalars(select(ShareLog).where(ShareLog.endpoint == f"mcp-client:{token['id']}"))).all()
    assert [row.payload["feature"] for row in rows] == ["mcp.get_device"] * 3
    assert all("serial numbers" in row.payload["fields"] and prefix not in json.dumps(row.payload) for row in rows)


async def test_a_name_is_read_only_when_the_search_found_every_mac_the_comparison_counts(mcp_env):
    """The device search lowers a name with the database, one character at a time; the name is then
    compared whole in Python. A Mac the comparison counts as the same name but the search never
    found would let another be read as the only Mac with it. Each answer is checked against the
    comparison run over the whole organization, not over what the search found."""
    from app.core.database import session_for_tenant
    from app.mcp.tools import _folded
    from app.models.schema import Device

    token = await _mint(mcp_env["browser"])
    client, raw, prefix = mcp_env["client"], token["token"], mcp_env["prefix"]
    # Names a Unicode case fold calls one and Postgres's ILIKE does not, or the other way round:
    # the sharp s, the capital sharp s, a final sigma, a ligature, the micro sign beside mu, an
    # accented capital, and two apostrophes that are one name.
    hostnames = [
        "Straße", "Strasse", "STRA\u1e9eE", "ΟΔΟΣ", "οδος", "\ufb01le", "file",
        "\u00b5lab", "\u03bclab", "CAFÉ", "café", "Kyle\u2019s Mac", "KYLE's mac",
    ]  # fmt: skip
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        seeded = [
            Device(
                mdm_provider="jamf",
                external_id=f"{prefix}-fold-{n}",
                serial_number=f"mcp-serial-fold-{n}-{prefix}",
                hostname=f"{prefix}-{hostname}",
                platform="macos",
            )
            for n, hostname in enumerate(hostnames)
        ]
        db.add_all(seeded)
        await db.commit()
        ids = {hostname: device.id for hostname, device in zip(hostnames, seeded, strict=True)}
    try:
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
            fleet = (await db.scalars(select(Device))).all()
        missing, shared = (
            "No current Mac has this hostname or serial number.",
            "More than one current Mac has this hostname or serial number.",
        )

        def counted(name):
            wanted = _folded(f"{prefix}-{name}")
            same = [d.id for d in fleet if wanted in (_folded(d.hostname), _folded(d.serial_number))]
            return same[0] if len(same) == 1 else shared if same else missing

        async def read(name):
            result = await _call(client, raw, "get_device", {"name": f"{prefix}-{name}"})
            if result.get("isError"):
                return result["structuredContent"]["error"].split(" Check")[0].split(" List")[0]
            return result["structuredContent"]["data"]["id"]

        # The last is a NUL, which Postgres cannot store and its search fails on: no Mac has it.
        typed = [
            "STRASSE", "strasse", "STRAßE", "stra\u1e9ee", "οδοσ", "FILE", "\ufb01LE",
            "\u00b5LAB", "\u039cLAB", "Café", "file\x00",
        ]  # fmt: skip
        answers = {name: await read(name) for name in [*hostnames, *typed, "kyle's MAC"]}
        assert answers == {name: counted(name) for name in answers}
        # The collision found in review: STRASSE is Strasse, and Straße is a Mac of its own.
        assert answers["STRASSE"] == ids["Strasse"] and answers["Straße"] == ids["Straße"]
        assert answers["FILE"] == ids["file"] and answers["Café"] == ids["café"]
        assert answers["kyle's MAC"] == shared and answers["file\x00"] == missing
    finally:
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
            await db.execute(delete(Device).where(Device.id.in_(ids.values())))
            await db.commit()


async def test_list_changes_takes_a_section_by_its_name_and_refuses_any_other(mcp_env):
    token = await _mint(mcp_env["browser"])
    named = await _call(mcp_env["client"], token["token"], "list_changes", {"section": "disk_encryption"})
    assert named.get("isError") is not True, named
    # Other tests in this database may have recorded changes; whatever is listed is in that section.
    assert {row["section"] for row in named["structuredContent"]["data"]["items"]} <= {"disk_encryption"}
    for word in ("FileVault", "Disk Encryption"):
        refused = await _call(mcp_env["client"], token["token"], "list_changes", {"section": word})
        assert refused["isError"] is True
        assert refused["structuredContent"]["error"].startswith("The tool arguments are invalid.")
        assert word not in json.dumps(refused)


async def test_grant_creation_requires_current_organization_and_finite_allowed_scopes(mcp_env):
    body = {"name": "MCP refused test", "scopes": READ_SCOPES, "expiresInDays": 1}
    browser = mcp_env["browser"]
    assert (await browser.post("/api/auth/tokens", json=body)).status_code == 409
    mismatch = await browser.post("/api/auth/tokens", json=body, headers={"X-Expected-Tenant-ID": str(mcp_env["other"])})
    assert mismatch.status_code == 409
    headers = {"X-Expected-Tenant-ID": str(OPERATIONAL_TENANT_ID)}
    assert (await browser.post("/api/auth/tokens", json={**body, "expiresInDays": None}, headers=headers)).status_code == 422
    dangerous = {**body, "scopes": [*READ_SCOPES, "account:write"]}
    assert (await browser.post("/api/auth/tokens", json=dangerous, headers=headers)).status_code == 422


async def test_revocation_during_a_tool_withholds_result_and_does_not_log_it_as_disclosed(mcp_env, monkeypatch):
    from app.core.database import session_for_tenant
    from app.mcp.tools import TOOLS
    from app.models.schema import ApiToken, ShareLog

    token = await _mint(mcp_env["browser"])

    async def revoke_while_running(arguments, request):
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
            await db.execute(update(ApiToken).where(ApiToken.id == token["id"]).values(revoked_at=datetime.now(UTC)))
            await db.commit()
        return {"private": "must not be returned after revocation"}

    monkeypatch.setitem(TOOLS, "list_devices", replace(TOOLS["list_devices"], execute=revoke_while_running))
    result = await _call(mcp_env["client"], token["token"], "list_devices")
    assert result["isError"] is True
    assert "must not be returned" not in json.dumps(result)
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        assert not (await db.scalars(select(ShareLog).where(ShareLog.endpoint == f"mcp-client:{token['id']}"))).all()


@pytest_asyncio.fixture(loop_scope="session")
async def switched_operator(mcp_env):
    """An independent home administrator acting as an analyst in the other organization."""
    from app.core.bootstrap import create_account
    from app.core.database import session_for_tenant
    from app.models.schema import Account, AccountTenant, ApiToken, LoginAttempt, ShareLog, UserSession

    suffix = uuid4().hex[:12]
    email = f"mcp-switched-{suffix}@example.com"
    password = f"mcp-switched-password-{suffix}"
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        account, _ = await create_account(
            db, email=email, display_name="Switched MCP operator", password=password, roles=("admin",)
        )
        account_id = account.id
        db.add(AccountTenant(account_id=account_id, tenant_id=mcp_env["other"], roles=["analyst"]))
        await db.commit()

    browser = httpx.AsyncClient(transport=httpx.ASGITransport(app=mcp_env["app"]), base_url=BASE_URL)
    try:
        login = await browser.post("/api/auth/login", json={"email": email, "password": password})
        assert login.status_code == 200, login.text
        browser.headers["X-CSRF-Token"] = browser.cookies.get("loon_csrf", "")
        switched = await browser.post("/api/auth/switch-tenant", json={"tenantId": str(mcp_env["other"])})
        assert switched.status_code == 200, switched.text
        assert switched.json()["roles"] == ["analyst"]
        browser.headers["X-CSRF-Token"] = browser.cookies.get("loon_csrf", "")
        yield {"browser": browser, "account_id": account_id, "tenant_id": mcp_env["other"]}
    finally:
        await browser.aclose()
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
            token_ids = (await db.scalars(select(ApiToken.id).where(ApiToken.account_id == account_id))).all()
        for tenant_id in (OPERATIONAL_TENANT_ID, mcp_env["other"]):
            async with session_for_tenant(tenant_id) as db:
                await db.execute(delete(ShareLog).where(ShareLog.endpoint.in_([f"mcp-client:{token}" for token in token_ids])))
                await db.commit()
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
            await db.execute(delete(ApiToken).where(ApiToken.account_id == account_id))
            await db.execute(delete(UserSession).where(UserSession.account_id == account_id))
            await db.execute(delete(AccountTenant).where(AccountTenant.account_id == account_id))
            account = await db.get(Account, account_id)
            await db.delete(account)
            await db.execute(delete(LoginAttempt).where(LoginAttempt.identifier == email))
            await db.commit()


async def test_switched_grant_stays_with_home_owner_and_reads_only_its_acting_organization(mcp_env, switched_operator):
    from app.core.database import session_for_tenant
    from app.models.schema import ApiToken, ApiTokenTenant

    acting = switched_operator["tenant_id"]
    token = await _mint(switched_operator["browser"], tenant_id=acting)
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        stored = await db.get(ApiToken, token["id"])
        assert stored is not None and stored.tenant_id == OPERATIONAL_TENANT_ID
        index = await db.get(ApiTokenTenant, stored.token_hash)
        assert index.tenant_id == acting
        assert index.home_tenant_id == OPERATIONAL_TENANT_ID
    async with session_for_tenant(acting) as db:
        assert await db.get(ApiToken, token["id"]) is None, "The credential itself must stay protected by home RLS."
    result = await _call(mcp_env["client"], token["token"], "list_devices", {"q": mcp_env["prefix"]})
    assert result.get("isError") is not True, result
    assert result["structuredContent"]["organizationId"] == str(acting)
    assert [row["id"] for row in result["structuredContent"]["data"]["items"]] == [mcp_env["devices"][acting]]


async def test_switched_token_list_and_revoke_are_filtered_to_active_organization(mcp_env, switched_operator):
    acting, browser = switched_operator["tenant_id"], switched_operator["browser"]
    target_token = await _mint(browser, tenant_id=acting)
    home_token = await _raw_token(OPERATIONAL_TENANT_ID, switched_operator["account_id"])
    headers = {"X-Expected-Tenant-ID": str(acting)}
    listed = await browser.get("/api/auth/tokens", headers=headers)
    assert listed.status_code == 200, listed.text
    assert [token["id"] for token in listed.json()] == [target_token["id"]]
    assert (await browser.delete(f"/api/auth/tokens/{home_token['id']}", headers=headers)).status_code == 404
    assert (await browser.delete(f"/api/auth/tokens/{target_token['id']}", headers=headers)).status_code == 204
    assert (await _rpc(mcp_env["client"], target_token["token"], "tools/list")).status_code == 401
    switched = await browser.post("/api/auth/switch-tenant", json={"tenantId": str(OPERATIONAL_TENANT_ID)})
    assert switched.status_code == 200, switched.text
    browser.headers["X-CSRF-Token"] = browser.cookies.get("loon_csrf", "")
    listed = await browser.get("/api/auth/tokens", headers={"X-Expected-Tenant-ID": str(OPERATIONAL_TENANT_ID)})
    assert listed.status_code == 200, listed.text
    assert [token["id"] for token in listed.json()] == [home_token["id"]]


async def test_switched_token_scopes_use_acting_roles_at_issuance_and_on_every_call(mcp_env, switched_operator):
    from app.core.database import session_for_tenant
    from app.models.schema import AccountRole, AccountTenant

    acting, browser = switched_operator["tenant_id"], switched_operator["browser"]
    scopes = [*READ_SCOPES, Permission.DEVICE_SYNC.value]
    token = await _mint(browser, tenant_id=acting, scopes=scopes)
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        await db.execute(
            update(AccountTenant)
            .where(AccountTenant.account_id == switched_operator["account_id"], AccountTenant.tenant_id == acting)
            .values(roles=["auditor"])
        )
        await db.commit()
    denied = await browser.post(
        "/api/auth/tokens",
        json={"name": "too wide", "scopes": scopes, "expiresInDays": 1},
        headers={"X-Expected-Tenant-ID": str(acting)},
    )
    assert denied.status_code == 422, denied.text  # Home admin must not lend its write permissions.
    denied_regular = await browser.post(
        "/api/auth/tokens", json={"name": "ordinary too wide", "scopes": ["connection:write"], "expiresInDays": 1}
    )
    assert denied_regular.status_code == 422
    listed = await _rpc(mcp_env["client"], token["token"], "tools/list")
    assert listed.status_code == 200, listed.text
    assert "start_inventory_sync" not in {tool["name"] for tool in listed.json()["result"]["tools"]}
    refused = await _call(mcp_env["client"], token["token"], "start_inventory_sync", {"connection_id": 1})
    assert refused["isError"] is True
    # Home role changes must not replace the distinct, current role in the target organization.
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        await db.execute(delete(AccountRole).where(AccountRole.account_id == switched_operator["account_id"]))
        db.add(AccountRole(account_id=switched_operator["account_id"], role="viewer", source="manual"))
        await db.commit()
    listed = await _rpc(mcp_env["client"], token["token"], "tools/list")
    assert listed.status_code == 200, listed.text
    assert "get_posture" in {tool["name"] for tool in listed.json()["result"]["tools"]}


async def test_removing_membership_revokes_switched_token_even_if_membership_returns(mcp_env, switched_operator):
    from app.core.database import session_for_tenant
    from app.models.schema import AccountTenant

    acting = switched_operator["tenant_id"]
    token = await _mint(switched_operator["browser"], tenant_id=acting)
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        await db.execute(
            delete(AccountTenant).where(
                AccountTenant.account_id == switched_operator["account_id"], AccountTenant.tenant_id == acting
            )
        )
        await db.commit()
    assert (await _rpc(mcp_env["client"], token["token"], "tools/list")).status_code == 401
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        db.add(AccountTenant(account_id=switched_operator["account_id"], tenant_id=acting, roles=["analyst"]))
        await db.commit()
    assert (await _rpc(mcp_env["client"], token["token"], "tools/list")).status_code == 401


async def test_account_disable_revokes_home_and_switched_grants_permanently(mcp_env, switched_operator):
    target = await _mint(switched_operator["browser"], tenant_id=switched_operator["tenant_id"])
    home = await _raw_token(OPERATIONAL_TENANT_ID, switched_operator["account_id"])
    path = f"/api/accounts/{switched_operator['account_id']}"
    disabled = await mcp_env["browser"].patch(path, json={"status": "disabled"})
    assert disabled.status_code == 200, disabled.text
    for token in (home, target):
        assert (await _rpc(mcp_env["client"], token["token"], "tools/list")).status_code == 401
    enabled = await mcp_env["browser"].patch(path, json={"status": "active"})
    assert enabled.status_code == 200, enabled.text
    for token in (home, target):
        assert (await _rpc(mcp_env["client"], token["token"], "tools/list")).status_code == 401


async def test_switched_grant_checks_consent_in_acting_organization(mcp_env, switched_operator):
    acting = switched_operator["tenant_id"]
    token = await _mint(switched_operator["browser"], tenant_id=acting)
    await _flag(OPERATIONAL_TENANT_ID, MCP_ACCESS_FLAG, False)
    try:
        assert (await _rpc(mcp_env["client"], token["token"], "tools/list")).status_code == 200
        await _flag(acting, MCP_ACCESS_FLAG, False)
        assert (await _rpc(mcp_env["client"], token["token"], "tools/list")).status_code == 403
    finally:
        await _flag(OPERATIONAL_TENANT_ID, MCP_ACCESS_FLAG, True)
        await _flag(acting, MCP_ACCESS_FLAG, True)


async def test_ordinary_scoped_bearer_also_honors_switched_organization(mcp_env, switched_operator):
    acting = switched_operator["tenant_id"]
    token = await _mint(switched_operator["browser"], tenant_id=acting, scopes=[Permission.DEVICE_READ.value])
    response = await mcp_env["client"].get(
        "/api/devices", params={"q": mcp_env["prefix"]}, headers={"Authorization": f"Bearer {token['token']}"}
    )
    assert response.status_code == 200, response.text
    assert [row["id"] for row in response.json()["items"]] == [mcp_env["devices"][acting]]
    assert (await _rpc(mcp_env["client"], token["token"], "tools/list")).status_code == 403


# --- Patch plans, patch delays, attributes and groups (#1137) --------------------------------

RESEARCH_MARKER = "mcp-research-marker"


@pytest_asyncio.fixture(loop_scope="session")
async def saved_plans(mcp_env):
    """One saved plan in each organization, investigated, with an AI result and a Jamf connection at home."""
    from app.core.database import session_for_tenant
    from app.models.schema import ApplicationPatchPlan, MdmConnection

    plans = {}
    for tenant_id in (OPERATIONAL_TENANT_ID, mcp_env["other"]):
        async with session_for_tenant(tenant_id) as db:
            plan = ApplicationPatchPlan(
                title=f"{mcp_env['prefix']} plan",
                created_by="mcp-plan-author@example.com",
                snapshot={
                    "organization": "MCP test",
                    "asOf": "2026-12-01T10:00:00+00:00",
                    "scopeDescription": "All Macs",
                    "applications": [
                        {"appHash": f"{n:032x}", "name": f"MCP plan app {n}", "options": [], "gaps": [], "steps": []}
                        for n in range(3)
                    ],
                    "operatorReview": {"owner": "Desktop team", "recordedBy": "mcp-plan-author@example.com"},
                },
                revision=3,
                research_status="completed",
                research_started_at=datetime.now(UTC),
                research={
                    "applications": [{"appHash": f"{0:032x}", "label": RESEARCH_MARKER, "status": "candidate"}],
                    "ai": {"status": "completed", "reportedModel": RESEARCH_MARKER, "priorities": {f"{0:032x}": [1, 4]}},
                    "detail": RESEARCH_MARKER,
                },
            )
            db.add(plan)
            await db.commit()
            plans[tenant_id] = str(plan.id)
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        connection = MdmConnection(
            name="MCP synthetic groups", provider="jamf", base_url="https://example.invalid", is_active=True
        )
        db.add(connection)
        await db.commit()
        connection_id = connection.id
    try:
        yield {"plans": plans, "connection": connection_id}
    finally:
        for tenant_id, plan_id in plans.items():
            async with session_for_tenant(tenant_id) as db:
                await db.execute(delete(ApplicationPatchPlan).where(ApplicationPatchPlan.id == plan_id))
                await db.commit()
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
            await db.execute(delete(MdmConnection).where(MdmConnection.id == connection_id))
            await db.commit()


async def test_a_saved_plan_is_read_in_its_own_organization_without_its_investigation(mcp_env, saved_plans):
    from app.core.database import session_for_tenant
    from app.models.schema import ApplicationPatchPlan, ShareLog

    token = await _mint(mcp_env["browser"])
    home, other = saved_plans["plans"][OPERATIONAL_TENANT_ID], saved_plans["plans"][mcp_env["other"]]
    listed = await _call(mcp_env["client"], token["token"], "list_patch_plans", {"page_size": 200})
    assert listed.get("isError") is not True, listed
    ids = {row["id"] for row in listed["structuredContent"]["data"]["items"]}
    assert home in ids and other not in ids

    result = await _call(mcp_env["client"], token["token"], "get_patch_plan", {"plan_id": home, "page_size": 2})
    assert result.get("isError") is not True, result
    plan = result["structuredContent"]["data"]
    assert (plan["id"], plan["revision"], plan["researchStatus"]) == (home, 3, "completed")
    assert plan["createdBy"] == "mcp-plan-author@example.com"
    assert [app["name"] for app in plan["snapshot"]["applications"]] == ["MCP plan app 0", "MCP plan app 1"]
    assert plan["applicationsPagination"] == {"page": 1, "pageSize": 2, "total": 3, "hasMore": True}
    assert plan["snapshot"]["operatorReview"]["owner"] == "Desktop team"
    assert plan["withheld"] == ["research", "sha256", "snapshot.organization", "snapshot.applications.options.url"]
    assert "research" not in plan and "sha256" not in plan and "organization" not in plan["snapshot"]
    # The whole MCP answer, text copy included, holds nothing the investigation wrote.
    assert RESEARCH_MARKER not in json.dumps(result) and "priorities" not in json.dumps(result)
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        stored = await db.get(ApplicationPatchPlan, home)
        assert stored.research["detail"] == RESEARCH_MARKER and stored.revision == 3  # Reading changed nothing.
        rows = (await db.scalars(select(ShareLog).where(ShareLog.endpoint == f"mcp-client:{token['id']}"))).all()
    disclosed = {row.payload["feature"]: row.payload["fields"] for row in rows}
    assert set(disclosed) == {"mcp.list_patch_plans", "mcp.get_patch_plan"}
    assert "operator review notes and reviewer email address" in disclosed["mcp.get_patch_plan"]
    assert RESEARCH_MARKER not in json.dumps(disclosed) and mcp_env["prefix"] not in json.dumps(disclosed)

    missing = await _call(mcp_env["client"], token["token"], "get_patch_plan", {"plan_id": other})
    assert missing["isError"] is True
    assert "not found in this organization" in missing["structuredContent"]["error"]
    assert mcp_env["prefix"] not in json.dumps(missing)


async def test_reading_a_plan_through_mcp_never_settles_a_stopped_investigation(mcp_env):
    """The plan route marks an investigation interrupted, and moves the revision on, the next time
    a plan is read whose investigation has been marked running for more than six minutes.
    `get_patch_plan` is read-only: its read leaves the plan as stored. Opening the plan in the
    app still settles it, and the tool then returns what the app stored."""
    from app.core.database import session_for_tenant
    from app.models.schema import ApplicationPatchPlan

    started = datetime.now(UTC) - timedelta(minutes=30)
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        plan = ApplicationPatchPlan(
            title=f"{mcp_env['prefix']} stopped investigation",
            created_by="mcp-plan-author@example.com",
            snapshot={"organization": "MCP test", "asOf": "2026-12-01T10:00:00+00:00", "applications": []},
            revision=5,
            research_status="running",
            research_started_at=started,
        )
        db.add(plan)
        await db.commit()
        plan_id = plan.id
    try:
        token = await _mint(mcp_env["browser"])

        async def read():
            answer = await _call(mcp_env["client"], token["token"], "get_patch_plan", {"plan_id": str(plan_id)})
            assert answer.get("isError") is not True, answer
            return answer["structuredContent"]["data"]

        for _ in range(2):
            data = await read()
            assert (data["researchStatus"], data["revision"]) == ("running", 5)
            assert datetime.fromisoformat(data["researchStartedAt"]) == started
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
            stored = await db.get(ApplicationPatchPlan, plan_id)
            assert (stored.research_status, stored.revision, stored.research) == ("running", 5, None)

        opened = await mcp_env["browser"].get(f"/api/application-patch-plans/{plan_id}")
        assert opened.status_code == 200, opened.text
        assert (opened.json()["researchStatus"], opened.json()["revision"]) == ("interrupted", 6)
        data = await read()
        assert (data["researchStatus"], data["revision"]) == ("interrupted", 6)
    finally:
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
            await db.execute(delete(ApplicationPatchPlan).where(ApplicationPatchPlan.id == plan_id))
            await db.commit()


async def test_attribute_and_group_reads_answer_from_the_real_routes(mcp_env, saved_plans):
    token = await _mint(mcp_env["browser"])
    client, connection = mcp_env["client"], saved_plans["connection"]

    registry = await _call(client, token["token"], "list_attributes", {"page_size": 200})
    assert registry.get("isError") is not True, registry
    attributes = registry["structuredContent"]["data"]
    assert attributes["total"] >= len(attributes["items"]) > 0
    chartable = next(row["key"] for row in attributes["items"] if row["origin"] == "jamf_inventory" and row["chartable"])

    # The connection travels as the route's own device filter, which the route parses and applies.
    for arguments in ({"key": chartable}, {"key": chartable, "connection_id": connection, "exact": True, "limit": 5}):
        counted = await _call(client, token["token"], "get_attribute_breakdown", arguments)
        assert counted.get("isError") is not True, counted
        breakdown = counted["structuredContent"]["data"]
        assert {"rows", "rowsPagination", "total", "notReported", "noValue", "otherValues", "otherDevices"} <= set(breakdown)
    assert breakdown["total"] == 0  # No Mac belongs to the synthetic connection.
    history = await _call(
        client, token["token"], "get_attribute_history", {"key": chartable, "connection_id": connection, "days": 7}
    )
    assert history.get("isError") is not True, history
    assert {"reason", "values", "days"} <= set(history["structuredContent"]["data"])

    groups = await _call(client, token["token"], "list_groups", {"connection_id": connection})
    assert groups.get("isError") is not True, groups
    assert groups["structuredContent"]["data"] == {"items": [], "page": 1, "pageSize": 50, "total": 0, "hasMore": False}
    everywhere = await _call(client, token["token"], "list_groups")
    assert everywhere.get("isError") is not True, everywhere

    for name, arguments, words in (
        ("get_group", {"connection_id": connection, "group_id": "404404"}, "Check both identifiers with list_groups"),
        ("get_attribute_breakdown", {"key": f"ea:{connection}:404404"}, "Check its key with list_attributes"),
        ("get_attribute_history", {"key": f"group:{connection}:404404"}, "Check its key with list_attributes"),
    ):
        missing = await _call(client, token["token"], name, arguments)
        assert missing["isError"] is True, missing
        assert words in missing["structuredContent"]["error"]


async def test_a_listed_attribute_key_is_read_by_both_tools_and_configured_choices_are_paged(mcp_env):
    """The round trip through the real routes: a key `list_attributes` returns is a key both readers
    take as written. And a pop-up attribute's configured choices all come back from the route,
    whatever `limit` is, so the tool pages them: no answer holds more rows than asked."""
    from app.changes.derive import merge_policy_settings
    from app.core.database import session_for_tenant
    from app.mdm.jamf.contract import canonicalize_extension_attribute_definition, canonicalize_smart_group
    from app.models.schema import ChangePolicy, MdmConnection
    from app.observations.ledger import record_observation

    choices = [f"Choice {n:02d}" for n in range(30)]
    definition = {"id": "1", "name": "MCP choices", "inputType": {"type": "POPUP", "popupChoices": choices}}
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        # Allowing value charts below writes this organization's one change-policy row, which other
        # test files insert plainly. It is put back as it was found.
        policy = await db.scalar(select(ChangePolicy))
        policy_before = policy and {
            "version": policy.version,
            "overrides": dict(policy.overrides),
            "updated_at": policy.updated_at,
        }
        connection = MdmConnection(name=f"{mcp_env['prefix']} attributes", provider="jamf", base_url="https://example.invalid")
        db.add(connection)
        await db.flush()
        cid = connection.id
        for observation in (
            canonicalize_extension_attribute_definition(definition),
            canonicalize_smart_group({"id": 1, "name": "MCP group"}),
        ):
            await record_observation(db, connection_id=cid, observation=observation, aperture_digest="mcp", trigger="sweep")
        await merge_policy_settings(db, {f"ea:{cid}:1": True})
        await db.commit()
    try:
        token = await _mint(mcp_env["browser"])
        client = mcp_env["client"]

        async def read(name, arguments):
            answer = await _call(client, token["token"], name, arguments)
            assert answer.get("isError") is not True, (name, arguments, answer)
            return answer["structuredContent"]["data"]

        keys, page = [], 1
        while True:
            listed = await read("list_attributes", {"page": page, "page_size": 200})
            keys += [row["key"] for row in listed["items"]]
            if not listed["hasMore"]:
                break
            page += 1
        assert keys == sorted(keys) and len(set(keys)) == len(keys) == listed["total"]
        mine = [key for key in keys if key in (f"ea:{cid}:1", f"group:{cid}:1")]
        assert mine == [f"ea:{cid}:1", f"group:{cid}:1"]

        # The group as the list route answers it: the row is an allowlist, without the advisory cost rank.
        groups = await read("list_groups", {"connection_id": cid})
        assert [(row["mdmConnectionId"], row["id"]) for row in groups["items"]] == [(cid, "1")]
        assert set(groups["items"][0]) == {
            *("mdmConnectionId", "id", "name", "smartGroup", "siteId", "members", "notMembers", "unknown"),
            *("criteriaCount", "lastDefinitionChange", "departedAt"),
        }
        for key in (*mine, next(key for key in keys if key.startswith("field:"))):
            for name in ("get_attribute_breakdown", "get_attribute_history"):
                await read(name, {"key": key})

        # Thirty configured choices and no Mac on this connection: the route answers thirty rows to limit=25.
        first = await read("get_attribute_breakdown", {"key": mine[0], "connection_id": cid})
        second = await read("get_attribute_breakdown", {"key": mine[0], "connection_id": cid, "page": 2})
        assert first["rowsPagination"] == {"page": 1, "pageSize": 25, "total": 30, "hasMore": True}
        assert second["rowsPagination"] == {"page": 2, "pageSize": 25, "total": 30, "hasMore": False}
        assert [row["value"] for row in first["rows"] + second["rows"]] == choices
        assert (len(first["rows"]), first["otherValues"], first["otherDevices"]) == (25, 0, 0)
        whole = await read("get_attribute_breakdown", {"key": mine[0], "connection_id": cid, "limit": 200})
        assert len(whole["rows"]) == 30 and whole["rowsPagination"]["hasMore"] is False
    finally:
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
            await db.execute(delete(MdmConnection).where(MdmConnection.id == cid))
            if policy_before is None:
                await db.execute(delete(ChangePolicy))
            else:
                await db.execute(update(ChangePolicy).values(**policy_before))
            await db.commit()
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        policy = await db.scalar(select(ChangePolicy))
        after = policy and {"version": policy.version, "overrides": dict(policy.overrides), "updated_at": policy.updated_at}
        assert after == policy_before


def _key_paths(node, prefix=""):
    """Every key in a JSON value, by its path from the top; a list's entries share their list's path."""
    if isinstance(node, dict):
        for key, value in node.items():
            yield prefix + key
            yield from _key_paths(value, f"{prefix}{key}.")
    elif isinstance(node, list):
        for item in node:
            yield from _key_paths(item, prefix)


async def test_a_plan_the_product_built_and_reviewed_is_read_by_the_allowlist(
    mcp_env,
    db,
    inventory,  # noqa: F811
    admin,  # noqa: F811
    flag_on,  # noqa: F811
    monkeypatch,
):
    """`_PLAN_SNAPSHOT` in `app.mcp.tools` is written by hand, key by key. This holds it to what
    the product writes: a plan built by `build_snapshot` and reviewed through the review route,
    read over MCP. Every key the saved plan holds, at every level, is either in the tool's answer
    or one of the paths `withheld` names. So a key the product gains later fails here until someone
    decides which it is, and a key misspelled in the allowlist fails here too. The patch catalog
    address is a mirror's, and it is nowhere in what the connection receives."""
    from app.core import patch_plans
    from app.models.schema import ApplicationPatchPlan, InstalledApp, JamfPatchTitle

    connection, app_hash, _ = inventory
    monkeypatch.setattr(patch_plans.settings, "jamf_patch_base_url", "https://patch-mirror.corp.example:8443/jamf/v1")
    title_id = "mcp-plan-" + uuid4().hex
    db.add(JamfPatchTitle(id=title_id, name="Alpha", current_version="3.0", last_modified="test-revision"))
    for row in (await db.scalars(select(InstalledApp).where(InstalledApp.app_hash == app_hash))).all():
        row.jamf_title_ids, row.ea_assumed, row.last_patch_check_at = [title_id], False, datetime.now(UTC)
    await db.commit()
    base, plan_id = "/api/application-patch-plans", None
    try:
        built = await admin.post(
            base, json={"appHashes": [app_hash], "scope": {"connectionId": connection}, "applicationScope": {"q": "Alpha"}}
        )
        assert built.status_code == 201, built.text
        plan_id = built.json()["id"]
        review = {"revision": built.json()["revision"], "owner": "Desktop team", "window": "Saturday night"}
        assert (await admin.patch(f"{base}/{plan_id}", json=review)).status_code == 200
        body = (await admin.get(f"{base}/{plan_id}")).json()
        sources = {option["source"] for option in body["snapshot"]["applications"][0]["options"]}
        assert sources == {"Jamf Patch", "Fleet"} and body["snapshot"]["operatorReview"]["owner"] == "Desktop team"
        assert "patch-mirror.corp.example:8443" in json.dumps(body)  # The route shows the plan's reader the mirror.

        token = await _mint(mcp_env["browser"])
        result = await _call(mcp_env["client"], token["token"], "get_patch_plan", {"plan_id": plan_id, "page_size": 200})
        assert result.get("isError") is not True, result
        answer = result["structuredContent"]["data"]
        saved, answered = set(_key_paths(body)), set(_key_paths(answer))
        left_out = {path for path in saved - answered if not path.startswith("research.")}
        assert left_out == set(answer["withheld"])
        assert answered - saved == {"withheld", "applicationsPagination"} | {
            f"applicationsPagination.{key}" for key in ("page", "pageSize", "total", "hasMore")
        }
        expected = json.loads(json.dumps(body["snapshot"]))
        del expected["organization"]
        for application in expected["applications"]:
            for option in application["options"]:
                del option["url"]
        assert answer["snapshot"] == expected  # What is kept is kept as saved.
        # The whole MCP answer, text copy included.
        assert "patch-mirror" not in json.dumps(result) and "corp.example" not in json.dumps(result)
    finally:
        await db.rollback()
        if plan_id:
            await db.execute(delete(ApplicationPatchPlan).where(ApplicationPatchPlan.id == plan_id))
        await db.execute(delete(JamfPatchTitle).where(JamfPatchTitle.id == title_id))
        await db.commit()


async def test_patch_delay_reads_answer_or_refuse_in_the_tools_own_words(mcp_env):
    from app.schemas.patch_policy import PatchPolicyFeedState

    token = await _mint(mcp_env["browser"])
    listed = await _call(mcp_env["client"], token["token"], "list_patch_delay_apps")
    assert listed.get("isError") is not True, listed
    answer = listed["structuredContent"]["data"]
    assert set(answer["feed"]) == {"state", "asOf", "coverageSince", "until"}
    assert answer["feed"]["state"] in PatchPolicyFeedState.__args__
    assert answer["apps"] is None or {"page", "pageSize", "total", "hasMore"} <= set(answer)
    for app in answer["apps"] or []:
        assert set(app) == {"app", "name", "bundleIds", "tracks", "sources"}

    # No app has this id, whatever copy of the data this database holds: the walk is refused.
    refused = await _call(mcp_env["client"], token["token"], "get_patch_delay_comparison", {"app": f"{mcp_env['prefix']}-no-app"})
    assert refused["isError"] is True
    assert "The patch delay comparison is refused for this app, track, source or window" in refused["structuredContent"]["error"]
    assert "list_patch_delay_apps" in refused["structuredContent"]["error"]


async def test_a_grant_is_offered_only_the_plan_attribute_and_group_tools_it_holds(mcp_env):
    scopes = [Permission.MCP_CONNECT.value, Permission.APP_READ.value]
    token = await _mint(mcp_env["browser"], scopes=scopes)
    listed = await _rpc(mcp_env["client"], token["token"], "tools/list")
    assert listed.status_code == 200, listed.text
    names = {tool["name"] for tool in listed.json()["result"]["tools"]}
    assert {"list_patch_delay_apps", "get_patch_delay_comparison"} <= names
    held_back = {"list_patch_plans", "get_patch_plan", "list_attributes", "get_attribute_breakdown", "get_attribute_history"}
    assert not names & (held_back | {"list_groups", "get_group"})
    for name in ("list_patch_plans", "list_attributes", "list_groups"):
        refused = await _call(mcp_env["client"], token["token"], name)
        assert refused["isError"] is True
        assert "unavailable to this connection" in refused["structuredContent"]["error"]


async def test_a_grant_without_the_vulnerability_scope_lists_plans_and_cannot_read_one(mcp_env, saved_plans, monkeypatch):
    """A saved plan carries the finding counts it saved, so reading one needs `vuln:read` as well as
    the two permissions its route asks for. That refusal is the tool's: the route would answer."""
    from app.core.database import session_for_tenant
    from app.mcp.tools import TOOLS
    from app.models.schema import ShareLog

    scopes = [Permission.MCP_CONNECT.value, Permission.APP_READ.value, Permission.DEVICE_READ.value]
    token = await _mint(mcp_env["browser"], scopes=scopes)
    listed = await _rpc(mcp_env["client"], token["token"], "tools/list")
    assert listed.status_code == 200, listed.text
    names = {tool["name"] for tool in listed.json()["result"]["tools"]}
    assert "list_patch_plans" in names and "get_patch_plan" not in names

    home = saved_plans["plans"][OPERATIONAL_TENANT_ID]
    plans = await _call(mcp_env["client"], token["token"], "list_patch_plans", {"page_size": 200})
    assert plans.get("isError") is not True, plans
    assert home in {row["id"] for row in plans["structuredContent"]["data"]["items"]}

    refused = await _call(mcp_env["client"], token["token"], "get_patch_plan", {"plan_id": home})
    assert refused["isError"] is True
    assert "unavailable to this connection" in refused["structuredContent"]["error"]
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        rows = (await db.scalars(select(ShareLog).where(ShareLog.endpoint == f"mcp-client:{token['id']}"))).all()
    assert {row.payload["feature"] for row in rows} == {"mcp.list_patch_plans"}

    # With the tool's own permissions taken away, the route answers this grant.
    monkeypatch.setitem(TOOLS, "get_patch_plan", replace(TOOLS["get_patch_plan"], permissions=(Permission.MCP_CONNECT,)))
    answered = await _call(mcp_env["client"], token["token"], "get_patch_plan", {"plan_id": home})
    assert answered.get("isError") is not True, answered
    assert answered["structuredContent"]["data"]["id"] == home


async def test_a_grant_without_the_vulnerability_scope_is_not_offered_the_application_list(
    mcp_env,
    inventory,  # noqa: F811
    monkeypatch,
):
    """Each application `/api/applications` lists carries its finding summary, and that route asks
    for `app:read` alone. So the tool asks for `vuln:read` as well, and that refusal is the tool's:
    the route would answer the same grant, summary and all."""
    from app.core.database import session_for_tenant
    from app.mcp.tools import TOOLS
    from app.models.schema import ShareLog

    _, alpha, _ = inventory
    full = await _mint(mcp_env["browser"])
    listed = await _call(mcp_env["client"], full["token"], "list_applications", {"q": "Alpha"})
    assert listed.get("isError") is not True, listed
    rows = listed["structuredContent"]["data"]["items"]
    assert alpha in {row["appHash"] for row in rows}
    assert all("assessment" in row["vulnerabilities"] for row in rows)

    scopes = [Permission.MCP_CONNECT.value, Permission.APP_READ.value, Permission.DEVICE_READ.value]
    token = await _mint(mcp_env["browser"], scopes=scopes)
    offered = await _rpc(mcp_env["client"], token["token"], "tools/list")
    assert offered.status_code == 200, offered.text
    names = {tool["name"] for tool in offered.json()["result"]["tools"]}
    assert "list_applications" not in names and "list_application_devices" in names
    refused = await _call(mcp_env["client"], token["token"], "list_applications", {"q": "Alpha"})
    assert refused["isError"] is True
    assert "unavailable to this connection" in refused["structuredContent"]["error"]
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        assert not (await db.scalars(select(ShareLog).where(ShareLog.endpoint == f"mcp-client:{token['id']}"))).all()

    # With the tool's own permissions taken away, the route answers this grant, summary and all.
    monkeypatch.setitem(TOOLS, "list_applications", replace(TOOLS["list_applications"], permissions=(Permission.MCP_CONNECT,)))
    answered = await _call(mcp_env["client"], token["token"], "list_applications", {"q": "Alpha"})
    assert answered.get("isError") is not True, answered
    assert answered["structuredContent"]["data"]["items"] == rows


@pytest.mark.parametrize(
    ("name", "arguments", "scopes", "words"),
    [
        ("list_patch_plans", {}, [Permission.APP_READ.value], "The fleet operation is not permitted"),
        ("get_patch_plan", {"plan_id": str(uuid4())}, [Permission.DEVICE_READ.value], "The fleet operation is not permitted"),
        ("list_patch_delay_apps", {}, [Permission.DEVICE_READ.value], "The fleet operation is not permitted"),
        (
            "get_patch_delay_comparison",
            {"app": "browser"},
            [Permission.DEVICE_READ.value],
            "The fleet operation is not permitted",
        ),
        ("list_attributes", {}, [Permission.APP_READ.value], "The fleet operation is not permitted"),
        (
            "get_attribute_breakdown",
            {"key": "field:general.platform"},
            [Permission.APP_READ.value],
            "review this connection's scopes, roles and feature settings",
        ),
        (
            "get_attribute_history",
            {"key": "field:general.platform"},
            [Permission.APP_READ.value],
            "review this connection's scopes, roles and feature settings",
        ),
        ("list_groups", {}, [Permission.APP_READ.value], "The fleet operation is not permitted"),
        ("get_group", {"connection_id": 1, "group_id": "1"}, [Permission.APP_READ.value], "The fleet operation is not permitted"),
    ],
)
async def test_each_route_refuses_on_its_own_when_its_tool_asks_for_too_little(
    mcp_env, monkeypatch, name, arguments, scopes, words
):
    """The tool's permission list is the first check and the route's is the second. With the first
    one taken away, the route still refuses a grant that lacks its permission, and nothing is logged
    as disclosed."""
    from app.core.database import session_for_tenant
    from app.mcp.tools import TOOLS
    from app.models.schema import ShareLog

    token = await _mint(mcp_env["browser"], scopes=[Permission.MCP_CONNECT.value, *scopes])
    monkeypatch.setitem(TOOLS, name, replace(TOOLS[name], permissions=(Permission.MCP_CONNECT,)))
    refused = await _call(mcp_env["client"], token["token"], name, arguments)
    assert refused["isError"] is True, refused
    assert words in refused["structuredContent"]["error"]
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        assert not (await db.scalars(select(ShareLog).where(ShareLog.endpoint == f"mcp-client:{token['id']}"))).all()
