"""Shared fixtures — the pure lane's, and the database lane's.

## Two lanes, one file

The pure-logic lane needs no session and runs anywhere `uv sync` does. The database
lane is every file gated on `RUN_DB_TESTS` (a `pytestmark` at the top of each), and
it needs a real Postgres: row-level security, `JSONB`, the `@>` containment filters
and the migrations under test have no SQLite stand-in — `Settings._require_asyncpg`
refuses any other URL outright (#29). Its three fixtures live here rather than in a
copy per file (#140: sixteen near-verbatim copies, and a docstring recipe that could
not be run from a host shell). Nothing here touches the database at import: every
fixture below imports the app lazily and connects only when a test asks for it, so
collecting this file with no Postgres present still leaves the pure lane runnable —
`create_async_engine` is lazy, and CI's first pytest step proves the point by running
the whole tree with no `DATABASE_URL` at all.

## Running the database lane locally

The same three steps CI takes (`.github/workflows/ci.yml`, the backend job). The
application role is a **non-superuser without BYPASSRLS** on purpose: a superuser
passes every tenancy test by bypassing the policies they exist to prove.

    # 1. A throwaway Postgres. Nothing else on the machine is touched, and the compose
    #    stack's own database publishes no host port by design, so do not reuse it.
    docker run -d --name loon-test-db -p 5432:5432 \
      -e POSTGRES_USER=looninspect -e POSTGRES_PASSWORD=looninspect -e POSTGRES_DB=looninspect \
      postgres:17-alpine

    # 2. The role CI creates, and a database it owns.
    docker exec loon-test-db psql -U looninspect -d looninspect \
      -c "CREATE ROLE looninspect_app LOGIN PASSWORD 'looninspect_app' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS" \
      -c "CREATE DATABASE looninspect_test OWNER looninspect_app"

    # 3. The lane, from backend/. The suite migrates the empty database itself. The
    #    superuser's URL is for tests/test_migration_round_trip_db.py alone, which creates
    #    and drops databases of its own with it, and skips without it.
    RUN_DB_TESTS=1 \
    DATABASE_URL=postgresql+asyncpg://looninspect_app:looninspect_app@localhost:5432/looninspect_test \
    ADMIN_DATABASE_URL=postgresql+asyncpg://looninspect:looninspect@localhost:5432/looninspect \
    ENCRYPTION_KEY="$(openssl rand -base64 32 | tr '+/' '-_')" \
    uv run --frozen pytest -q

One thing that reads like a regression and is not, and one that reads like a local
mess and is a defect:

- **Keep `ENCRYPTION_KEY` stable for the life of the database.** Connections and
  destinations written under one key fail to decrypt under another ("Failed to decrypt
  stored value") in files far from the one you changed. Put the key in your shell
  once, or drop and recreate `looninspect_test` when you rotate it — a rotated key is
  the one reason this database is ever worth recreating.
- **Rows outlive the run, and the fixtures are written for that.** They are
  get-or-create, so a re-run never trips a unique constraint, and a fixture that
  deletes a row other rows can point at clears the referencing rows first — on setup
  as well as teardown, so the next run tidies up after one that crashed before its own
  (`tests/test_backup_secrecy_db.py`). That is the contract CONTRIBUTING.md states:
  the suite is re-runnable against one database, and a second full run reports the
  counts the first did. So a failure that appears only once the database holds a
  previous run's rows is a defect in the suite, not a database to recreate — in #514 it
  was five errors in fixture setup, in a file the change under review had never
  touched, on a foreign key a leftover delivery row held. Read which constraint it
  tripped and fix that fixture, or file it. Recreating the database buries the defect
  and hands it to the next person.

Without `uv` on the host, the application image carries it: put the database on a
docker network instead of a host port, build the image (`docker build -t looninspect-app .`
at the repo root), and run step 3 inside it with the repo mounted at `/repo`, the working
directory `/repo/backend`, a named volume for the environment (`-v loon-test-venv:/venv
-e UV_PROJECT_ENVIRONMENT=/venv/env -e UV_CACHE_DIR=/venv/cache -e UV_LINK_MODE=copy`,
`--user root`) and the database host set to the container's name. Mount the repo root,
not `backend/`: the registry tests read `../docs` and `../README.md`.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

import httpx
import pytest
import pytest_asyncio
from cryptography.fernet import Fernet

from app.core.config import settings

if TYPE_CHECKING:
    from tests.jamf_fake import FakeJamf


# --- the pure lane --------------------------------------------------------------------


@pytest.fixture(autouse=True)
def ollama_memory_state():
    """The Ollama memory limit counts background calls per process (`app.core.ollama`), and
    its fifth call makes a request and writes a share-log row. No test inherits another's
    count: a check that fired by test order would land in whichever test ran fifth."""
    from app.ai import adapters
    from app.core import ollama

    states = (ollama._background_calls, ollama._unheld, adapters._ollama_start_bytes)
    for state in states:
        state.clear()
    yield
    for state in states:
        state.clear()
    assert ollama._unloading is None, "a test left background work waiting on an Ollama unload"


@pytest.fixture(autouse=True)
def held_audit_runs():
    """Repeated refusals are counted per process (`app.core.audit.audit_repeated`), so a refusal in one test would
    otherwise be counted, not written, in the next. Every test starts and ends with none held."""
    from app.core import audit

    audit.forget_held_runs()
    yield
    audit.forget_held_runs()


@pytest.fixture
def real_apple_requirements() -> None:
    """Ask for this to have Apple's three requirements judged for real: `apple_stand_in` steps aside."""


@pytest.fixture(autouse=True)
def apple_stand_in(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> bool:
    """Every test runs against a stand-in Mac that just meets Apple's three requirements (#1185):
    macOS 27.2 and an Apple M2, stated for whatever endpoint is asked about, and a window
    measured at 8,192 tokens. Without it every test that saves an Apple card and expects an
    answer would be refused, in twenty-odd files that are about something else. The version and
    chip still pass through the real thresholds, so raising one fails here first.

    A test of the requirements themselves asks for `real_apple_requirements` and gets the real
    reads and the real stored measurement. `tests/test_ai_host_detect.py` proves both halves:
    the stand-in is on unless asked, and off when asked."""
    if "real_apple_requirements" in request.fixturenames:
        return False
    from app.core import apple_requirements as requirements

    async def stated(card):
        return False, "27.2", "Apple M2"

    def measured(stored, bound, others_pass=True):
        return requirements.Check("window", requirements.PASS, "window_ok")

    monkeypatch.setattr(requirements, "host_facts", stated)
    monkeypatch.setattr(requirements, "stored_window", measured)
    return True


@pytest.fixture
def encryption_key(monkeypatch: pytest.MonkeyPatch) -> str:
    """A valid Fernet key installed on the live settings object.

    `get_encryption_key()` reads `settings.encryption_key` on every call rather than
    caching it at import, so patching the attribute is sufficient and needs no reload.
    """
    key = Fernet.generate_key().decode()
    monkeypatch.setattr(settings, "encryption_key", key)
    return key


@pytest.fixture
def no_encryption_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """Explicitly unset the key.

    Not a no-op: `Settings` reads `backend/.env` if one exists, so a developer with
    `ENCRYPTION_KEY` set locally would otherwise see the missing-key tests fail while
    CI passed. Asserting the absence rather than assuming it keeps the two identical.
    """
    monkeypatch.setattr(settings, "encryption_key", None)


# --- the database lane ----------------------------------------------------------------
#
# Session-scoped where the work is done once (the migrated schema, the bootstrapped
# tenants) and function-scoped where a test needs its own session. All on the session
# event loop: `app.core.database`'s engine is created once and its pooled connections
# belong to whichever loop first used them, so a per-function loop would hand the second
# test a connection from a closed loop — which surfaces as "attached to a different
# loop" rather than anything about the code under test. Every gated file therefore
# carries `pytest.mark.asyncio(loop_scope="session")` in its `pytestmark`.
#
# A file whose tests need more than these — a second tenant, accounts of its own, a
# per-test clean slate — defines that as its own fixture in the file, named for what it
# adds (`accounts`, `seeded`, `clean`), rather than redefining these under the same name.


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def tenant_ready() -> None:
    """The migrated schema and the bootstrapped tenants — the floor every DB test stands
    on. Idempotent, so a persistent local database is migrated once and left alone."""
    from app.core.bootstrap import bootstrap_tenants
    from app.core.database import init_db, unscoped_session

    await init_db()
    async with unscoped_session() as db:
        await bootstrap_tenants(db)


@pytest_asyncio.fixture(loop_scope="session")
async def db(tenant_ready):
    """A session bound to the operational tenant — what the application's own request
    path hands a route, RLS included."""
    from app.core.database import session_for_tenant
    from app.core.tenancy import OPERATIONAL_TENANT_ID

    async with session_for_tenant(OPERATIONAL_TENANT_ID) as session:
        yield session


@pytest.fixture
def jamf(monkeypatch: pytest.MonkeyPatch) -> FakeJamf:
    """A Jamf Pro tenant answered by `tests.jamf_fake.FakeJamf` over an httpx mock
    transport, patched in at `JamfClient.http` so every ingest path — sweep, run-now,
    webhook, catalog — talks to it without knowing. Returned so a test can seed the
    fleet, edit a record between sweeps, or read back what was requested."""
    from app.mdm.jamf.client import JamfClient
    from tests.jamf_fake import FakeJamf

    fake = FakeJamf()

    @asynccontextmanager
    async def _mock_http(self):
        async with httpx.AsyncClient(transport=httpx.MockTransport(fake.handler)) as client:
            yield client

    monkeypatch.setattr(JamfClient, "http", _mock_http)
    return fake
