"""A locked (identifier, address) pair's sign-ins are written once a lock, then counted until the lock ends
(app.api.auth's locked branch, app.core.audit.audit_repeated), and a passkey sign-in's unreadable answers are written
once a minute through the whole app. Needs Postgres: the lock is the `login_attempts` row. The run's own mechanics are
tests/test_audit_repeats.py.
"""

from __future__ import annotations

import json
import logging
import os
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from sqlalchemy import delete, select

from app.api.auth import _LOCKOUT_THRESHOLD, router
from app.core import audit
from app.core.audit import AuditAction
from app.core.auth import as_utc
from app.core.database import get_db, session_for_tenant, unscoped_session
from app.core.middleware import RequestContextMiddleware
from app.models.schema import LoginAttempt, Tenant

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]
LOGIN = "/api/auth/login"
WRONG = {"password": "not-the-password"}


@pytest.fixture
def trail(monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    """Every record the audit trail is handed, in order, kept here rather than in a file."""
    records: list[dict] = []
    trail_logger = logging.getLogger("tests.audit_repeats_db.trail")
    handler = logging.Handler()
    handler.emit = lambda record: records.append(json.loads(record.getMessage()))
    trail_logger.handlers, trail_logger.propagate = [handler], False
    trail_logger.setLevel(logging.INFO)
    monkeypatch.setattr(audit, "_audit_logger", lambda tenant_key: trail_logger)
    return records


@pytest_asyncio.fixture(loop_scope="session")
async def sign_in_page(tenant_ready):
    """The sign-in routes behind the request context, on a tenant of this test's own, whose lockout rows go with it."""
    tenant_id = uuid.uuid4()
    async with unscoped_session() as db:
        db.add(Tenant(id=tenant_id, slug=f"repeats-{tenant_id.hex}", name="Repeated refusals test", kind="operational"))
        await db.commit()
    app = FastAPI()
    app.include_router(router)
    app.add_middleware(RequestContextMiddleware)

    async def scoped_db():
        async with session_for_tenant(tenant_id) as db:
            yield db

    app.dependency_overrides[get_db] = scoped_db
    try:
        yield tenant_id, app
    finally:
        async with session_for_tenant(tenant_id) as db:
            await db.execute(delete(LoginAttempt))
            await db.commit()
        async with unscoped_session() as db:
            await db.execute(delete(Tenant).where(Tenant.id == tenant_id))
            await db.commit()


def _browser(app: FastAPI, ip: str = "192.0.2.1") -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=app, client=(ip, 50000))
    return httpx.AsyncClient(transport=transport, base_url="https://inspect.example.com", headers={"User-Agent": "Browser/1.0"})


async def _lock(browser: httpx.AsyncClient, email: str) -> None:
    for _ in range(_LOCKOUT_THRESHOLD):
        assert (await browser.post(LOGIN, json={"email": email, **WRONG})).status_code == 401
    assert (await browser.post(LOGIN, json={"email": email, **WRONG})).status_code == 429


async def _locked_until(tenant_id: uuid.UUID, email: str) -> datetime:
    async with session_for_tenant(tenant_id) as db:
        attempt = (await db.scalars(select(LoginAttempt).where(LoginAttempt.identifier == email))).one()
        return as_utc(attempt.locked_until)


def _blocked(trail: list[dict]) -> list[tuple[str, str, int | None]]:
    return [
        (r["action"], r["metadata"]["attempted_email"], r["metadata"].get("repeated"))
        for r in trail
        if r["action"].startswith("auth.login.blocked")
    ]


def _warnings(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.name == "app.api.auth" and r.getMessage() == "login blocked by lockout"]


async def test_a_locked_pair_is_written_and_logged_once_and_counted_until_the_lock_ends(
    sign_in_page, trail, caplog, monkeypatch
) -> None:
    tenant_id, app = sign_in_page
    caplog.set_level(logging.WARNING, logger="app.api.auth")
    email = f"repeat-{uuid.uuid4().hex[:8]}@example.com"
    async with _browser(app) as browser:
        await _lock(browser, email)
        for _ in range(29):
            assert (await browser.post(LOGIN, json={"email": email, **WRONG})).status_code == 429
    assert _blocked(trail) == [("auth.login.blocked", email, None)]
    assert [r["metadata"]["failure_count"] for r in trail if r["action"] == "auth.login.blocked"] == [_LOCKOUT_THRESHOLD]
    assert len(_warnings(caplog)) == 1

    until = await _locked_until(tenant_id, email)
    monkeypatch.setattr(audit, "_now", lambda: until)
    audit.audit(AuditAction.LOGOUT)
    closing = [r for r in trail if r["action"] == "auth.login.blocked.repeated"]
    assert len(closing) == 1
    fields = ("attempted_email", "failure_count", "repeated", "several_addresses")
    assert {key: closing[0]["metadata"][key] for key in fields} == {
        "attempted_email": email,
        "failure_count": _LOCKOUT_THRESHOLD,
        "repeated": 29,
        "several_addresses": False,
    }
    assert closing[0]["ip"] == "192.0.2.1"
    assert datetime.fromisoformat(closing[0]["metadata"]["last_repeat_at"]) <= until


async def test_two_locked_pairs_are_two_runs(sign_in_page, trail) -> None:
    _, app = sign_in_page
    first, second = (f"repeat-{uuid.uuid4().hex[:8]}@example.com" for _ in range(2))
    async with _browser(app) as browser, _browser(app, "198.51.100.7") as elsewhere:
        await _lock(browser, first)
        await _lock(elsewhere, first)
        await _lock(browser, second)
        for _ in range(5):
            for client, email in ((browser, first), (elsewhere, first), (browser, second)):
                assert (await client.post(LOGIN, json={"email": email, **WRONG})).status_code == 429
    written = [(r["metadata"]["attempted_email"], r["ip"]) for r in trail if r["action"] == "auth.login.blocked"]
    assert sorted(written) == sorted([(first, "192.0.2.1"), (first, "198.51.100.7"), (second, "192.0.2.1")])
    assert not [r for r in trail if r["action"] == "auth.login.blocked.repeated"]


async def test_a_new_lock_on_the_same_pair_is_written_as_its_own_run(sign_in_page, trail) -> None:
    tenant_id, app = sign_in_page
    email = f"repeat-{uuid.uuid4().hex[:8]}@example.com"
    async with _browser(app) as browser:
        await _lock(browser, email)
        # The lock ends, as it would after its minute; the next wrong password locks the pair again, for longer.
        async with session_for_tenant(tenant_id) as db:
            attempt = (await db.scalars(select(LoginAttempt).where(LoginAttempt.identifier == email))).one()
            attempt.locked_until = datetime.now(UTC) - timedelta(seconds=1)
            await db.commit()
        assert (await browser.post(LOGIN, json={"email": email, **WRONG})).status_code == 401
        for _ in range(3):
            assert (await browser.post(LOGIN, json={"email": email, **WRONG})).status_code == 429
    written = [r for r in trail if r["action"] == "auth.login.blocked"]
    assert [r["metadata"]["failure_count"] for r in written] == [_LOCKOUT_THRESHOLD, _LOCKOUT_THRESHOLD + 1]


async def test_unreadable_passkey_answers_through_the_whole_app_are_one_record_a_minute(trail, monkeypatch) -> None:
    from app.main import app

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, client=("192.0.2.1", 50000)), base_url="https://passkeys.example.com"
    ) as browser:
        for _ in range(50):
            assert (await browser.post("/api/auth/login/passkey", json={"credential": {}})).status_code == 400
        moved = datetime.now(UTC) + audit.REPEATS_HELD_FOR
        monkeypatch.setattr(audit, "_now", lambda: moved)
        assert (await browser.post("/api/auth/login/passkey", json={"credential": {}})).status_code == 400
    refused = [(r["action"], r["metadata"].get("repeated"), r["ip"]) for r in trail if r["action"].startswith("auth.passkey")]
    assert refused == [
        ("auth.passkey.refused", None, "192.0.2.1"),
        ("auth.passkey.refused.repeated", 49, "192.0.2.1"),
        ("auth.passkey.refused", None, "192.0.2.1"),
    ]
