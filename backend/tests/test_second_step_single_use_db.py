"""One second-step code answers one request, however two of them arrive (#653; docs/auth-design.md §4.6),
against real Postgres.

Two routes take a code: the second sign-in step and My Account's new recovery codes. These pin that no two
requests check one on the same reading of the factor, and that what an administrator does to the account
meanwhile is met rather than written over. The requests are held where they would pass each other, as
tests/test_credential_generation_db.py holds its own, so the order is the same on every run.
"""
# ruff: noqa: F811 — imported pytest fixtures are injected by name.

from __future__ import annotations

import asyncio
import os
from datetime import UTC, datetime
from types import SimpleNamespace

import httpx
import pyotp
import pytest
import pytest_asyncio
from sqlalchemy import func, select, text

from app.api import accounts as account_routes
from app.api import auth as sign_in_routes
from app.api import mfa as factor_routes
from app.core import mfa, passkeys
from app.core.database import session_for_tenant
from app.core.security import verify_password
from app.core.tenancy import OPERATIONAL_TENANT_ID
from app.main import app  # noqa: F401 — at import, so its logging is set up before caplog attaches
from app.models.schema import AccountTenant, AuthIdentity, UserSession
from tests.test_credential_generation_db import _client, _contain, _sign_in, people  # noqa: F401
from tests.test_tenant_switch_db import accounts, second_tenant  # noqa: F401

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]


@pytest_asyncio.fixture(loop_scope="session")
async def owner(people):
    """The owner: a session signed in before a second factor was on, that factor, and its ten recovery codes."""
    secret, (codes, hashes) = mfa.mint_secret(), mfa.mint_recovery_codes()
    async with _client() as client:
        assert (await _sign_in(client, people.owner)).status_code == 200
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
            factor = AuthIdentity(account_id=people.owner_id, provider=mfa.PROVIDER, subject=people.owner_id)
            factor.secret_encrypted, factor.recovery_codes = secret, hashes
            factor.confirmed_at = datetime.now(UTC)
            db.add(factor)
            await db.commit()
        yield SimpleNamespace(email=people.owner, id=people.owner_id, client=client, totp=pyotp.TOTP(secret), codes=codes)


async def _challenge(owner: SimpleNamespace) -> str:
    async with _client() as caller:
        return (await _sign_in(caller, owner.email)).json()["challenge"]


async def _answer(challenge: str, code: str) -> httpx.Response:
    async with _client() as caller:
        return await caller.post("/api/auth/login/mfa", json={"challenge": challenge, "code": code})


async def _new_codes(owner: SimpleNamespace, code: str) -> httpx.Response:
    return await owner.client.post("/api/auth/mfa/recovery-codes", json={"code": code})


async def _end_the_sign_ins(how: str, people: SimpleNamespace, owner: SimpleNamespace) -> int:
    """`_contain`, and an administrator removing the factor; the owner's own change comes from another session,
    signed in with a recovery code just now."""
    async with _client() as other:
        if how == "change":
            body = {"challenge": await _challenge(owner), "code": owner.codes[9]}
            assert (await other.post("/api/auth/login/mfa", json=body)).status_code == 200
            other.headers["X-CSRF-Token"] = other.cookies["loon_csrf"]
        if how != "remove":
            return await _contain(how, people, other)
        assert (await _sign_in(other, people.admin)).status_code == 200
        return (await other.delete(f"/api/accounts/{owner.id}/mfa")).status_code


@pytest.fixture
def together(monkeypatch):
    """The first two calls of the named steps return at one moment, once both have run: two requests that have each
    read the factor, and been counted, before either checks its code."""

    def arm(*steps: tuple[object, str]) -> None:
        both, arrivals = asyncio.Barrier(2), iter((True, True))

        def meeting(real):
            async def step(*args, **kwargs):
                result = await real(*args, **kwargs)
                if next(arrivals, False):
                    await asyncio.wait_for(both.wait(), 10)
                return result

            return step

        for module, name in steps:
            monkeypatch.setattr(module, name, meeting(getattr(module, name)))

    return arm


@pytest.fixture
def hold(monkeypatch):
    """Stop the first call of a step until released: before it runs or, with `after`, once it has."""

    def arm(module, name: str, *, after: bool = False) -> SimpleNamespace:
        gate, real = SimpleNamespace(reached=asyncio.Event(), release=asyncio.Event()), getattr(module, name)

        async def step(*args, **kwargs):
            first, result = not gate.reached.is_set(), await real(*args, **kwargs) if after else None
            if first:
                gate.reached.set()
                await gate.release.wait()
            return result if after else await real(*args, **kwargs)

        monkeypatch.setattr(module, name, step)
        return gate

    return arm


async def _past(gate: SimpleNamespace, held, other) -> tuple:
    """What both came to, with `other` sent while `held` stands at its gate, and waiting on a lock when it is let go."""
    waiting = text("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock'")
    held = asyncio.create_task(held)
    await asyncio.wait_for(gate.reached.wait(), 10)
    other = asyncio.create_task(other)
    try:
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as db, asyncio.timeout(10):
            while not await db.scalar(waiting):
                await db.execute(text("SELECT pg_stat_clear_snapshot()"))
                await asyncio.sleep(0.01)
    finally:
        # Whatever the wait saw: a request left held would keep its rows from the cleanup too.
        gate.release.set()
        await asyncio.wait([held, other])
    return held.result(), other.result()


async def _stored(owner: SimpleNamespace) -> list[str]:
    """The hashes of the recovery codes the account has left; none once it has no factor."""
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        factor = select(AuthIdentity.recovery_codes).filter_by(account_id=owner.id, provider=mfa.PROVIDER)
        return list(await db.scalar(factor) or [])


async def _are_stored(shown: httpx.Response, owner: SimpleNamespace) -> bool:
    codes, hashes = shown.json()["recoveryCodes"], await _stored(owner)
    return len(codes) == len(hashes) == 10 and all(map(verify_password, hashes, codes))


async def _second_step_sessions(owner: SimpleNamespace) -> int:
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        signed_in = UserSession.auth_method.in_([mfa.METHOD_TOTP, mfa.METHOD_RECOVERY])
        return await db.scalar(select(func.count(UserSession.id)).where(UserSession.account_id == owner.id, signed_in))


@pytest.mark.parametrize("kind", ["totp", "recovery"])
async def test_one_code_sent_twice_at_once_signs_in_once(owner, together, kind):
    """After a mistyped one from the same address, whose count the one that signs in drops."""
    code, challenge = owner.totp.now() if kind == "totp" else owner.codes[0], await _challenge(owner)
    assert (await _answer(challenge, "not-a-code")).status_code == 401
    together((sign_in_routes, "_count_challenge_answer"))
    answers = await asyncio.gather(*(_answer(challenge, code) for _ in range(2)))
    signed, refused = sorted(answers, key=lambda answer: answer.status_code)
    assert (signed.status_code, refused.status_code) == (200, 401), refused.text
    assert "That code was not accepted" in refused.json()["detail"]
    assert await _second_step_sessions(owner) == 1
    assert len(await _stored(owner)) == (10 if kind == "totp" else 9)


async def test_two_recovery_codes_sent_at_once_are_both_spent(owner, together):
    challenge = await _challenge(owner)
    together((sign_in_routes, "_count_challenge_answer"))
    answers = await asyncio.gather(*(_answer(challenge, code) for code in owner.codes[:2]))
    assert [answer.status_code for answer in answers] == [200, 200]
    assert len(await _stored(owner)) == 8
    for spent in owner.codes[:2]:
        assert (await _answer(await _challenge(owner), spent)).status_code == 401


async def test_one_code_asks_for_new_recovery_codes_once(owner, together):
    code = owner.totp.now()
    together((factor_routes, "_count_answer"))
    answers = await asyncio.gather(*(_new_codes(owner, code) for _ in range(2)))
    fresh, refused = sorted(answers, key=lambda answer: answer.status_code)
    assert (fresh.status_code, refused.status_code) == (200, 401), refused.text
    assert await _are_stored(fresh, owner), "the ten codes shown are the ten that work"


async def test_one_code_does_not_answer_a_sign_in_and_a_request_for_new_codes(owner, together):
    code, challenge = owner.totp.now(), await _challenge(owner)
    together((sign_in_routes, "_count_challenge_answer"), (factor_routes, "_count_answer"))
    answers = await asyncio.gather(_answer(challenge, code), _new_codes(owner, code))
    assert sorted(answer.status_code for answer in answers) == [200, 401]


async def test_an_old_recovery_code_does_not_write_the_old_set_over_the_new_one(owner, hold):
    """The sign-in read the factor before the codes were replaced, and checks its code after it."""
    gate = hold(sign_in_routes, "_count_answer")
    signing_in = asyncio.create_task(_answer(await _challenge(owner), owner.codes[0]))
    await asyncio.wait_for(gate.reached.wait(), 10)
    fresh = await _new_codes(owner, owner.totp.now())
    gate.release.set()
    assert (fresh.status_code, (await signing_in).status_code) == (200, 401), fresh.text
    assert await _are_stored(fresh, owner)


async def test_a_sign_in_and_a_request_for_new_codes_do_not_deadlock(owner, hold):
    """Both take the account's row before the factor's. A sign-in that wrote the factor first would hold the row the
    new codes go to while it waited for the account they hold, and one of the two would be a 500."""
    challenge = await _challenge(owner)
    gate = hold(factor_routes, "lock_active_session", after=True)
    fresh, signed = await _past(gate, _new_codes(owner, owner.totp.now()), _answer(challenge, owner.codes[0]))
    assert (fresh.status_code, signed.status_code) == (200, 401)  # its code was replaced while it waited
    assert await _are_stored(fresh, owner)


@pytest.mark.parametrize("how", ["disable", "reset", "remove", "change"])
async def test_a_session_ended_while_it_asks_for_new_codes_gets_none(people, owner, hold, how):
    gate = hold(factor_routes, "_count_answer")
    asking = asyncio.create_task(_new_codes(owner, owner.totp.now()))
    await asyncio.wait_for(gate.reached.wait(), 10)
    ended, before = await _end_the_sign_ins(how, people, owner), await _stored(owner)
    gate.release.set()
    assert (ended, (await asking).status_code) == (200 if how == "disable" else 204, 401)
    assert await _stored(owner) == before


@pytest.mark.parametrize(
    ("how", "module", "step"),
    [
        ("reset", passkeys, "remove"),
        ("disable", account_routes, "end_all_credentials"),
        ("remove", account_routes, "revoke_all_sessions"),
        ("remove", sign_in_routes, "create_session"),
    ],
)
async def test_a_code_that_meets_a_containment_signs_nobody_in(people, owner, hold, caplog, how, module, step):
    """The refusal is the challenge's and the log line says why, whichever waited for the other: the code, or, with
    the sign-in held at its session's write, the act that removes the factor the session would name."""
    answering, ending = _answer(await _challenge(owner), owner.totp.now()), _end_the_sign_ins(how, people, owner)
    # Keep each admin transaction open after revocation, while it holds the account lock.
    gate = hold(module, step, after=module is account_routes)
    if module is sign_in_routes:
        answer, ended = await _past(gate, answering, ending)
    else:
        ended, answer = await _past(gate, ending, answering)
    assert (ended, answer.status_code) == (200 if how == "disable" else 204, 401), answer.text
    assert "expired or is not valid" in answer.json()["detail"]
    assert await _second_step_sessions(owner) == 0
    (line,) = [record for record in caplog.records if record.getMessage().startswith("sign-in challenge refused")]
    assert ("auth.mfa.removed" if module is sign_in_routes else "the audit log says which") in line.getMessage()


async def test_a_session_switched_to_another_organization_gets_new_recovery_codes(owner, accounts, second_tenant):
    """The factor's row lives with the account, in the organization it signs in to (#1332)."""
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        db.add(AccountTenant(account_id=owner.id, tenant_id=second_tenant, roles=["viewer"]))
        await db.commit()
    switched = await owner.client.post("/api/auth/switch-tenant", json={"tenantId": str(second_tenant)})
    assert switched.status_code == 200, switched.text
    owner.client.headers["X-CSRF-Token"] = owner.client.cookies["loon_csrf"]
    fresh = await _new_codes(owner, owner.totp.now())
    assert fresh.status_code == 200, fresh.text
    assert await _are_stored(fresh, owner)
