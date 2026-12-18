"""Each signed-in operation can run with one pooled connection, including its separate tenant reads."""
# ruff: noqa: F811 — imported pytest fixtures are injected by name.

import os
import time
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api.auth import _EVERY_ADDRESS
from app.core import database, mfa
from app.core.feature_flags import AI_FEATURES_FLAG
from app.core.tenancy import IDENTITY_RESOLUTION_TENANT_ID, OPERATIONAL_TENANT_ID
from app.mcp.policy import MCP_ACCESS_FLAG
from app.models.schema import ApiToken, AuthIdentity, FeatureFlag, LoginAttempt
from tests.test_mcp_db import _flag, _mint
from tests.test_second_step_budget_db import EMAIL, LOCKED, _new_codes, _second_step_rows, _signed_in, _wrong, enrolled  # noqa: F401
from tests.test_tenant_switch_db import accounts, admin, second_tenant  # noqa: F401

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]


@pytest_asyncio.fixture(loop_scope="session")
async def one_connection(tenant_ready, monkeypatch):
    engine = create_async_engine(database.engine.url, pool_size=1, max_overflow=0, pool_timeout=1, hide_parameters=True)
    try:
        with monkeypatch.context() as patch:
            patch.setattr(database, "_session_factory", async_sessionmaker(engine, expire_on_commit=False))
            yield
            assert engine.pool.checkedout() == 0
    finally:
        await engine.dispose()


async def test_new_recovery_codes_share_one_connection_with_their_counts(enrolled, one_connection):
    account_id, totp = enrolled
    cookies = await _signed_in(totp)
    address = "192.0.2.50"
    refused = await _new_codes(cookies, _wrong(totp), address)
    assert refused.status_code == 401
    assert await _second_step_rows() == {"second step, every address": 1}

    fresh = await _new_codes(cookies, totp.at(int(time.time()) + 30), address)
    assert fresh.status_code == 200
    assert len(fresh.json()["recoveryCodes"]) == 10
    assert await _second_step_rows() == {}
    async with database.session_for_tenant(OPERATIONAL_TENANT_ID) as saved:
        factor = await saved.scalar(select(AuthIdentity).filter_by(account_id=account_id, provider=mfa.PROVIDER))
        assert mfa.consume_recovery_code(factor, fresh.json()["recoveryCodes"][0])


@pytest.mark.parametrize(
    ("scope", "message"),
    [("192.0.2.50", "Too many failed attempts"), (_EVERY_ADDRESS, LOCKED)],
)
async def test_recovery_code_wait_returns_the_only_connection(enrolled, one_connection, scope, message):
    _, totp = enrolled
    address = "192.0.2.50"
    cookies = await _signed_in(totp, address)
    async with database.session_for_tenant(IDENTITY_RESOLUTION_TENANT_ID) as db:
        db.add(LoginAttempt(identifier=EMAIL, ip=scope, locked_until=datetime.now(UTC) + timedelta(minutes=5)))
        await db.commit()

    refused = await _new_codes(cookies, totp.at(int(time.time()) + 30), address)
    assert refused.status_code == 429
    assert message in refused.json()["detail"]
    # The fixture checks the pool at teardown, including on these early returns.


async def test_mcp_connection_check_uses_one_connection_across_organizations(admin, db, second_tenant, one_connection):
    switched = await admin.post("/api/auth/switch-tenant", json={"tenantId": str(second_tenant)})
    assert switched.status_code == 200
    admin.headers["X-CSRF-Token"] = admin.cookies.get("loon_csrf", "")
    grant = await _mint(admin, tenant_id=second_tenant)
    headers = {"X-Expected-Tenant-ID": str(second_tenant)}
    try:
        await _flag(second_tenant, AI_FEATURES_FLAG, True)
        await _flag(second_tenant, MCP_ACCESS_FLAG, True)
        checked = await admin.post("/api/mcp/test", json={"token": grant["token"]}, headers=headers)
        assert checked.status_code == 200
        assert checked.json()["organizationId"] == str(second_tenant)
        assert checked.json()["toolCount"] > 0

        await _flag(second_tenant, MCP_ACCESS_FLAG, False)
        refused = await admin.post("/api/mcp/test", json={"token": grant["token"]}, headers=headers)
        assert refused.status_code == 403
    finally:
        await db.execute(delete(ApiToken).where(ApiToken.id == grant["id"]))
        await db.commit()
        async with database.session_for_tenant(second_tenant) as other:
            await other.execute(delete(FeatureFlag).where(FeatureFlag.key.in_([AI_FEATURES_FLAG, MCP_ACCESS_FLAG])))
            await other.commit()
