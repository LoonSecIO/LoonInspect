"""Seed the question set's fleet into a tenant of its own, through the product's own paths (#1169).

In order, as the spike's seed did: an administrator; the AI flag, MCP access, the AI consent and
data sharing at `keys`, so the corpus answers; the synthetic epoch through `load_epoch_if_new`;
the three connections; two sweeps of the fleet through `POST /api/mdm/connections/{id}/sync`
against `FakeJamf`, the fleet changed between them; the Lab connection's sync, which Jamf answers
with a 401; and an expiring MCP grant holding the read scopes alone.

The tenant is the suite's own, so no other suite's rows reach an answer. It is cleared whole
before seeding and again after, so a rerun against one database finds what the first run found.
The epoch is the process's one library: it is removed afterwards, leaving no corpus loaded, the
state every other suite assumes (`tests/test_vuln_library_db.py`). `seeded()` clears however the
seeding or the block ends, a seed that fails part-way included.
"""

from __future__ import annotations

import json
import secrets
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import delete

from tests.agent import fleet

TENANT_ID = uuid.UUID("00000000-0000-0000-0000-000000001169")
EMAIL = "question-set-operator@example.com"
READ_SCOPES = "mcp:connect device:read app:read vuln:read connection:read system:read destination:read audit:read".split()  # noqa: SIM905


@dataclass(frozen=True)
class Seeded:
    tenant_id: uuid.UUID
    grant: str  # the MCP grant's raw token: the read scopes only, never written anywhere
    connections: dict[str, int]
    runs: dict[str, str]


async def clear() -> None:
    """Every row of the suite's tenant, children first, and the library."""
    from app.core.database import session_for_tenant
    from app.core.vuln import NO_CORPUS, forget_tenant_tiers, loaded_corpus
    from app.core.vuln_library import refresh_from_db
    from app.mdm.patch.matching import reset_catalog_cache
    from app.models.schema import Base, VulnLibraryEpoch, VulnLibraryRow, VulnLibraryTitle

    async with session_for_tenant(TENANT_ID) as db:
        for table in reversed(Base.metadata.sorted_tables):
            if "tenant_id" in table.c:
                await db.execute(delete(table).where(table.c.tenant_id == TENANT_ID))
        for model in (VulnLibraryRow, VulnLibraryTitle, VulnLibraryEpoch):
            await db.execute(delete(model))
        await db.commit()
        await refresh_from_db(db)
    forget_tenant_tiers()
    reset_catalog_cache()
    assert loaded_corpus() is NO_CORPUS


async def leftovers() -> dict[str, int]:
    """What `clear()` should have removed and did not: the tenant's rows by table, and the library's."""
    from sqlalchemy import func, select

    from app.core.database import session_for_tenant
    from app.models.schema import Base, VulnLibraryEpoch, VulnLibraryRow, VulnLibraryTitle

    found = {}
    async with session_for_tenant(TENANT_ID) as db:
        for table in Base.metadata.sorted_tables:
            if "tenant_id" in table.c:
                found[table.name] = await db.scalar(select(func.count()).select_from(table).where(table.c.tenant_id == TENANT_ID))
        for model in (VulnLibraryRow, VulnLibraryTitle, VulnLibraryEpoch):
            found[model.__tablename__] = await db.scalar(select(func.count()).select_from(model))
    return {name: count for name, count in found.items() if count}


@asynccontextmanager
async def seeded() -> AsyncIterator[Seeded]:
    """The fleet for the block, cleared after it however the seeding or the block ends. Jamf is
    faked only while seeding."""
    try:
        with pytest.MonkeyPatch.context() as monkeypatch:
            fleet_seeded = await seed(monkeypatch)
        yield fleet_seeded
    finally:
        await clear()


async def _token(db, account_id: uuid.UUID, name: str, scopes: list[str]) -> str:
    from app.core.security import hash_token
    from app.core.tokens import generate_token
    from app.models.schema import ApiToken, ApiTokenTenant

    minted = generate_token()
    expires = datetime.now(UTC) + timedelta(days=1)
    db.add(
        ApiToken(
            id=minted.token_id,
            account_id=account_id,
            name=name,
            token_hash=hash_token(minted.secret),
            scopes=scopes,
            expires_at=expires,
        )
    )
    await db.flush()
    db.add(ApiTokenTenant(token_hash=hash_token(minted.secret), tenant_id=TENANT_ID))
    await db.commit()
    return minted.raw


async def seed(monkeypatch: pytest.MonkeyPatch) -> Seeded:
    from app.core.database import unscoped_session
    from app.core.tenancy import reset_tenant_id, set_tenant_id
    from app.models.schema import Tenant

    async with unscoped_session() as db:
        if await db.get(Tenant, TENANT_ID) is None:
            db.add(Tenant(id=TENANT_ID, slug="agent-question-set", name="Agent question set", kind="operational"))
            await db.commit()
    await clear()
    acting = set_tenant_id(TENANT_ID)  # where a request stands: the corpus gate reads the acting tenant from context
    try:
        return await _seed(monkeypatch)
    finally:
        reset_tenant_id(acting)


async def _seed(monkeypatch: pytest.MonkeyPatch) -> Seeded:
    from app.core.bootstrap import create_account
    from app.core.content_keys import app_full_key, app_title_key
    from app.core.database import session_for_tenant
    from app.core.feature_flags import AI_FEATURES_FLAG
    from app.core.sharing import get_or_create_settings, remember_tier
    from app.core.vuln_library import CorpusPointer, load_epoch_if_new
    from app.main import app
    from app.mcp.policy import MCP_ACCESS_FLAG
    from app.mdm.jamf.client import JamfClient
    from app.models.schema import FeatureFlag, MdmConnection
    from tests.jamf_fake import FakeJamf
    from tests.test_vuln_library import CORPUS_URL, _rewritten
    from tests.test_vuln_library_db import _serving

    async with session_for_tenant(TENANT_ID) as db:
        # Never signed in with: the sweeps and the reads go by token.
        account, _ = await create_account(
            db, email=EMAIL, display_name="Question set operator", password=secrets.token_urlsafe(24), roles=("admin",)
        )
        db.add_all([FeatureFlag(key=AI_FEATURES_FLAG, enabled=True), FeatureFlag(key=MCP_ACCESS_FLAG, enabled=True)])
        sharing = await get_or_create_settings(db)
        sharing.tier, sharing.ai_inference = "keys", True
        await db.commit()
        remember_tier(sharing)
        rows, titles = fleet.epoch(app_full_key, app_title_key)
        bundle, signature = _rewritten(rows=rows, titles=titles, manifest={"asof": fleet.CORPUS_ASOF})
        pointer = CorpusPointer(signature=signature, asof=datetime.fromisoformat(fleet.CORPUS_ASOF), url=CORPUS_URL)
        assert await load_epoch_if_new(db, pointer, transport=_serving(bundle)) is not None, "the synthetic epoch was refused"
        connections = {}
        for name, host, active in fleet.CONNECTIONS:
            credentials = json.dumps({"clientId": "synthetic-client", "clientSecret": "synthetic-placeholder"})
            row = MdmConnection(
                name=name, provider="jamf", base_url=f"https://{host}", credentials_encrypted=credentials, is_active=active
            )
            db.add(row)
            await db.commit()
            connections[name] = row.id
        sweeper = await _token(db, account.id, "Question set sweeps", ["device:sync"])
        grant = await _token(db, account.id, "Question set reads", READ_SCOPES)

    jamf = FakeJamf()
    jamf.departments = [{"id": key, "name": name} for key, name in fleet.DEPARTMENTS.items()]
    jamf.buildings = [{"id": key, "name": name} for key, name in fleet.BUILDINGS.items()]
    macs = fleet.build_fleet()

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.host == fleet.FAILING_HOST:
            return httpx.Response(401, json={"httpStatus": 401, "errors": [{"code": "INVALID_CLIENT"}]})
        return jamf.handler(request)

    @asynccontextmanager
    async def http(self):
        async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
            yield client

    monkeypatch.setattr(JamfClient, "http", http)
    runs = {}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://question-set.invalid") as client:
        for label, name in (("first", "Synthetic Jamf"), ("second", "Synthetic Jamf"), ("failed", "Lab Jamf")):
            if label == "second":
                fleet.second_sweep(macs)
            records = [fleet.jamf_record(mac) for mac in macs]
            jamf.real, jamf.synthetic, jamf._extra = records[0], records[1], records[2:]
            response = await client.post(
                f"/api/mdm/connections/{connections[name]}/sync", headers={"Authorization": f"Bearer {sweeper}"}
            )
            assert response.status_code == 202, response.text
            runs[label] = response.json()["jobId"]
    return Seeded(TENANT_ID, grant, connections, runs)
