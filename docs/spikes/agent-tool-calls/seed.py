"""Seed the synthetic fleet into an empty database, through the product's own paths.

Run from backend/ against a throwaway Postgres (never a database with a real tenant):

    uv run --frozen python ../docs/spikes/agent-tool-calls/seed.py STATE.json

What it does, in order: migrate and bootstrap; one synthetic admin; the AI flag, MCP access
and the AI-inference consent on, data sharing at `keys` so the corpus answers; a synthetic
vulnerability epoch loaded through `load_epoch_if_new`; three Jamf connections; two sweeps of
the synthetic fleet through `POST /api/mdm/connections/{id}/sync` against `FakeJamf`, with
the fleet changed in between; one sync that fails; and an expiring MCP grant with the read
scopes only. STATE.json (outside the repository, mode 0600) receives the grant and the ids.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parents[2] / "backend"
sys.path[:0] = [str(BACKEND), str(HERE)]

import httpx  # noqa: E402

import fleet as synthetic  # noqa: E402

EMAIL = "spike-operator@example.com"
PASSWORD = "spike-operator-password-not-a-secret"
READ_SCOPES = ["mcp:connect", "device:read", "app:read", "vuln:read", "connection:read", "system:read", "destination:read", "audit:read"]
FAILING_HOST = "lab-synthetic.jamfcloud.com"


async def main(state_path: Path) -> None:
    from sqlalchemy import select

    from app.core.bootstrap import bootstrap_tenants, create_account
    from app.core.content_keys import app_full_key, app_title_key
    from app.core.database import init_db, session_for_tenant, unscoped_session
    from app.core.security import hash_token
    from app.core.sharing import get_or_create_settings, remember_tier
    from app.core.tenancy import OPERATIONAL_TENANT_ID, set_tenant_id
    from app.core.tokens import generate_token
    from app.core.vuln_library import CorpusPointer, load_epoch_if_new
    from app.main import app
    from app.mcp.policy import MCP_ACCESS_FLAG
    from app.mdm.jamf.client import JamfClient
    from app.models.schema import Account, ApiToken, ApiTokenTenant, FeatureFlag, MdmConnection
    from tests.jamf_fake import FakeJamf
    from tests.test_vuln_library import CORPUS_URL, _rewritten
    from tests.test_vuln_library_db import _serving

    await init_db()
    async with unscoped_session() as db:
        await bootstrap_tenants(db)
    tenant = OPERATIONAL_TENANT_ID
    set_tenant_id(tenant)

    async with session_for_tenant(tenant) as db:
        if (await db.execute(select(Account).where(Account.email == EMAIL))).scalars().first():
            raise SystemExit("This database is already seeded. Drop and recreate it to seed again.")
        account, _ = await create_account(db, email=EMAIL, display_name="Synthetic operator", password=PASSWORD, roles=("admin",))
        account_id = account.id
        for key in ("ai_features", MCP_ACCESS_FLAG):
            db.add(FeatureFlag(key=key, enabled=True))
        await db.commit()
        settings_row = await get_or_create_settings(db)
        settings_row.tier = "keys"
        settings_row.ai_inference = True
        await db.commit()
        remember_tier(settings_row)

        bundle, signature = _rewritten(
            rows=synthetic.epoch_rows(app_full_key),
            titles=synthetic.epoch_titles(app_title_key),
            manifest={"asof": synthetic.CORPUS_ASOF},
        )
        pointer = CorpusPointer(signature=signature, asof=datetime.fromisoformat(synthetic.CORPUS_ASOF), url=CORPUS_URL)
        library = await load_epoch_if_new(db, pointer, transport=_serving(bundle))
        if library is None:
            raise SystemExit("The synthetic epoch was refused; read the log above.")

        connections = {}
        for name, host, active in (
            ("Synthetic Jamf", "synthetic.jamfcloud.com", True),
            ("Lab Jamf", FAILING_HOST, True),
            ("Old Jamf", "old-synthetic.jamfcloud.com", False),
        ):
            row = MdmConnection(
                name=name,
                provider="jamf",
                base_url=f"https://{host}",
                credentials_encrypted=json.dumps({"clientId": "synthetic-client", "clientSecret": "synthetic-secret"}),
                is_active=active,
            )
            db.add(row)
            await db.commit()
            connections[name] = row.id

    fake = FakeJamf()
    fake.departments = [{"id": key, "name": name} for key, name in synthetic.DEPARTMENTS.items()]
    fake.buildings = [{"id": key, "name": name} for key, name in synthetic.BUILDINGS.items()]
    macs = synthetic.build_fleet()
    template = fake.synthetic

    def load_fleet() -> None:
        records = [synthetic.jamf_record(mac, template) for mac in macs]
        fake.real, fake.synthetic, fake._extra = records[0], records[1], records[2:]

    def route(request: httpx.Request) -> httpx.Response:
        if request.url.host == FAILING_HOST:
            return httpx.Response(401, json={"httpStatus": 401, "errors": [{"code": "INVALID_CLIENT"}]})
        return fake.handler(request)

    @asynccontextmanager
    async def mock_http(self):
        async with httpx.AsyncClient(transport=httpx.MockTransport(route)) as client:
            yield client

    JamfClient.http = mock_http

    browser = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://spike.example.com")
    login = await browser.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD})
    login.raise_for_status()
    browser.headers["X-CSRF-Token"] = browser.cookies.get("loon_csrf", "")

    async def sync(connection_id: int) -> dict:
        response = await browser.post(f"/api/mdm/connections/{connection_id}/sync")
        print("sync", connection_id, response.status_code, response.text[:300])
        return response.json()

    load_fleet()
    first = await sync(connections["Synthetic Jamf"])
    synthetic.second_sweep(macs)
    load_fleet()
    second = await sync(connections["Synthetic Jamf"])
    failed = await sync(connections["Lab Jamf"])
    await browser.aclose()

    minted = generate_token()
    async with session_for_tenant(tenant) as db:
        db.add(
            ApiToken(
                id=minted.token_id,
                account_id=account_id,
                name="Agent spike (read tools)",
                token_hash=hash_token(minted.secret),
                scopes=READ_SCOPES,
                expires_at=datetime.now(UTC) + timedelta(days=7),
            )
        )
        await db.flush()
        db.add(ApiTokenTenant(token_hash=hash_token(minted.secret), tenant_id=tenant))
        await db.commit()

    state = {
        "tenant": str(tenant),
        "account_id": str(account_id),
        "email": EMAIL,
        "token": minted.raw,
        "connections": connections,
        "runs": {"first": first.get("jobId"), "second": second.get("jobId"), "failed": failed.get("jobId")},
        "seeded_at": datetime.now(UTC).isoformat(),
    }
    old = os.umask(0o077)
    try:
        state_path.write_text(json.dumps(state, indent=2))
    finally:
        os.umask(old)
    print("seeded; state written to", state_path)


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1])))
