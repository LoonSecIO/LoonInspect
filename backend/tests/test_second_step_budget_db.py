"""The second sign-in step's budgets (#653; docs/auth-design.md §4.6) against real Postgres.

The address lockout counts what one address does. These pin what it could not: refused codes
also count against the account, from every address together, and against the challenge they
answer, so holding the password is not enough to guess the six digits by sending each guess
from a new address. Every caller here is an in-process client whose TCP peer address is set on
the transport: what `request.client.host` reports with no proxy believed.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import logging
import os
import time
from collections import Counter
from datetime import UTC, datetime

import httpx
import pyotp
import pytest
import pytest_asyncio
from sqlalchemy import delete, select

from app.core import mfa
from app.core.database import session_for_tenant
from app.core.tenancy import OPERATIONAL_TENANT_ID
from app.main import app  # at import, so its logging is set up before caplog attaches

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]
EMAIL, PASSWORD = "second-step-budget@example.com", "second-step-budget-password"
NOT_ACCEPTED = "That code was not accepted"
SPENT = "Start again from the password step"
LOCKED = "locked for an hour, from every address"


async def _forget(account_id: str | None = None) -> None:
    from app.models.schema import AuthIdentity, LoginAttempt, UserSession

    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        if account_id is not None:
            await db.execute(delete(UserSession).where(UserSession.account_id == account_id))
            await db.execute(
                delete(AuthIdentity).where(AuthIdentity.account_id == account_id, AuthIdentity.provider == mfa.PROVIDER)
            )
        await db.execute(delete(LoginAttempt).where(LoginAttempt.identifier == EMAIL))
        await db.commit()


@pytest_asyncio.fixture(loop_scope="session")
async def enrolled(tenant_ready):
    """One viewer this suite owns with a fresh confirmed second factor and no lockout rows, and
    its authenticator; the factor, its sessions and its rows are removed again afterwards."""
    from app.core.bootstrap import create_account
    from app.models.schema import Account, AuthIdentity

    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        account = (await db.execute(select(Account).where(Account.email == EMAIL))).scalars().first()
        if account is None:
            account, _ = await create_account(db, email=EMAIL, display_name="second step", password=PASSWORD, roles=("viewer",))
            await db.commit()
        account_id = account.id
    await _forget(account_id)
    secret = mfa.mint_secret()
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        db.add(
            AuthIdentity(
                account_id=account_id,
                provider=mfa.PROVIDER,
                subject=account_id,
                secret_encrypted=secret,
                confirmed_at=datetime.now(UTC),
            )
        )
        await db.commit()
    yield account_id, pyotp.TOTP(secret)
    await _forget(account_id)


@pytest.fixture
def distinct_challenges(monkeypatch):
    """A challenge is its account and expiry, signed: two minted in one second are one token,
    and share one challenge's answers. Here each is minted as if a second before the last, so
    every password step a test takes earns a challenge of its own, good for the test's length."""
    original, start, earlier = mfa.challenge_token, int(time.time()), itertools.count(1)
    monkeypatch.setattr(
        mfa,
        "challenge_token",
        lambda account_id, generation, now=None: original(
            account_id, generation, now=datetime.fromtimestamp(start - next(earlier), UTC)
        ),
    )


@pytest.fixture
def audited() -> list[dict]:
    """What the operational tenant's audit trail is sent while the test runs."""
    from app.core.audit import _audit_logger

    captured: list[dict] = []
    handler, tenant_logger = logging.Handler(), _audit_logger(str(OPERATIONAL_TENANT_ID))
    handler.emit = lambda record: captured.append(json.loads(record.getMessage()))
    tenant_logger.addHandler(handler)
    yield captured
    tenant_logger.removeHandler(handler)


def _client(address: str) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, client=(address, 50000)), base_url="https://second-step.example.com"
    )


async def _challenge(address: str = "192.0.2.1") -> str:
    async with _client(address) as caller:
        answer = await caller.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD})
        assert answer.status_code == 202, answer.text
        return answer.json()["challenge"]


async def _answer(challenge: str, code: str, address: str) -> httpx.Response:
    async with _client(address) as caller:
        return await caller.post("/api/auth/login/mfa", json={"challenge": challenge, "code": code})


def _wrong(totp: pyotp.TOTP) -> str:
    """A six-digit code that is right at no step near now, whatever the clock does meanwhile."""
    now = int(time.time())
    right = {totp.at(now + 30 * step) for step in range(-3, 4)}
    return next(code for code in (f"{n:06d}" for n in range(100000, 100010)) if code not in right)


def _right(totp: pyotp.TOTP) -> str:
    return totp.now()


async def _second_step_rows() -> dict[str, int]:
    from app.models.schema import LoginAttempt

    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        rows = (await db.execute(select(LoginAttempt).where(LoginAttempt.identifier == EMAIL))).scalars().all()
    return {row.ip: row.failure_count for row in rows if row.ip.startswith("second step, ")}


async def test_refused_codes_from_many_addresses_lock_the_accounts_second_step(enrolled, distinct_challenges, audited, caplog):
    account_id, totp = enrolled
    answers = []
    for first in (1, 6):  # two challenges, five answers each, every one from an address of its own
        challenge = await _challenge()
        for host in range(first, first + 5):
            answers.append(await _answer(challenge, _wrong(totp), f"203.0.113.{host}"))
    assert [(a.status_code, NOT_ACCEPTED in a.json()["detail"]) for a in answers] == [(401, True)] * 10

    # The right code, on a fresh challenge from an address never seen: the account is locked.
    locked = await _answer(await _challenge(), _right(totp), "198.51.100.99")
    assert locked.status_code == 429 and LOCKED in locked.json()["detail"], locked.text
    # The password step is not what is locked; the code is still owed after it.
    assert len(await _challenge("198.51.100.100")) > 0

    (event,) = [record for record in audited if record["action"] == "auth.mfa.locked"]
    assert (event["target_id"], event["outcome"], event["tenant_id"]) == (account_id, "failure", str(OPERATIONAL_TENANT_ID))
    assert (event["metadata"]["refused"], event["metadata"]["addresses"]) == (10, 10)
    (line,) = [record for record in caplog.records if record.getMessage().startswith("second step locked for an hour")]
    assert line.levelno == logging.WARNING and "another administrator resets it on Settings › Accounts" in line.getMessage()


async def test_one_challenge_takes_five_answers_and_then_asks_for_the_password_again(enrolled, distinct_challenges):
    _, totp = enrolled
    challenge = await _challenge()
    for host in range(1, 6):
        wrong = await _answer(challenge, _wrong(totp), f"203.0.113.{host}")
        assert wrong.status_code == 401 and NOT_ACCEPTED in wrong.json()["detail"], wrong.text
    # The sixth answer is not checked, even the right one from a new address.
    spent = await _answer(challenge, _right(totp), "203.0.113.6")
    assert spent.status_code == 401 and SPENT in spent.json()["detail"], spent.text

    # Six refused answers are under the account's budget: a fresh challenge signs in, and the
    # account's count and its challenge's row go with the sign-in.
    assert len(await _second_step_rows()) == 2
    signed = await _answer(await _challenge(), _right(totp), "203.0.113.7")
    assert signed.status_code == 200, signed.text
    assert await _second_step_rows() == {}


async def test_answers_sent_at_once_are_each_counted(enrolled, distinct_challenges, audited):
    """Counted before they are checked, so thirty answers at once cannot all be checked against
    one old count: ten are, and the lock is announced once."""
    _, totp = enrolled
    challenges = [await _challenge() for _ in range(6)]
    answers = await asyncio.gather(
        *(
            _answer(challenge, _wrong(totp), f"203.0.113.{5 * index + n + 1}")
            for index, challenge in enumerate(challenges)
            for n in range(5)
        )
    )
    assert Counter(answer.status_code for answer in answers) == {401: 10, 429: 20}
    assert all(NOT_ACCEPTED in answer.json()["detail"] for answer in answers if answer.status_code == 401)
    assert len([record for record in audited if record["action"] == "auth.mfa.locked"]) == 1


async def test_a_password_step_between_wrong_codes_does_not_reset_the_addresss_count(enrolled):
    """The address lockout still counts across challenges: the password is the half already
    proven, so a password step between wrong codes leaves their count standing."""
    _, totp = enrolled
    challenge = await _challenge("198.51.100.5")
    for _ in range(4):
        assert (await _answer(challenge, _wrong(totp), "198.51.100.5")).status_code == 401
    challenge = await _challenge("198.51.100.5")
    assert (await _answer(challenge, _wrong(totp), "198.51.100.5")).status_code == 401
    assert (await _answer(challenge, _right(totp), "198.51.100.5")).status_code == 429


async def _signed_in(totp: pyotp.TOTP, address: str = "192.0.2.50") -> httpx.Cookies:
    """A session through the second step, as its cookies; the sign-in clears every count."""
    async with _client(address) as caller:
        answer = await caller.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD})
        signed = await caller.post("/api/auth/login/mfa", json={"challenge": answer.json()["challenge"], "code": _right(totp)})
        assert signed.status_code == 200, signed.text
        return caller.cookies


async def _new_codes(cookies: httpx.Cookies, code: str, address: str) -> httpx.Response:
    """New recovery codes asked for by that session, from `address`."""
    async with _client(address) as caller:
        caller.cookies.update(cookies)
        caller.headers["X-CSRF-Token"] = cookies.get("loon_csrf", "")
        return await caller.post("/api/auth/mfa/recovery-codes", json={"code": code})


async def test_wrong_codes_for_new_recovery_codes_count_against_the_account_from_every_address(enrolled, audited, caplog):
    """One signed-in session asking for new recovery codes, each wrong code from an address of
    its own, meets the account's budget as a sign-in does: the tenth locks the second step,
    for new codes and for signing in, the right code included."""
    account_id, totp = enrolled
    cookies = await _signed_in(totp)
    assert await _second_step_rows() == {}
    answers = [await _new_codes(cookies, _wrong(totp), f"203.0.113.{host}") for host in range(20, 30)]
    assert [a.status_code for a in answers] == [401] * 10, [a.text for a in answers]

    later = totp.at(int(time.time()) + 30)  # right, and not the step the sign-in spent
    locked = await _new_codes(cookies, later, "198.51.100.120")
    assert locked.status_code == 429 and LOCKED in locked.json()["detail"], locked.text
    # The same lock holds the sign-in's second step.
    refused = await _answer(await _challenge("198.51.100.121"), later, "198.51.100.121")
    assert refused.status_code == 429 and LOCKED in refused.json()["detail"], refused.text

    (event,) = [record for record in audited if record["action"] == "auth.mfa.locked"]
    assert (event["target_id"], event["metadata"]["refused"], event["metadata"]["addresses"]) == (account_id, 10, 10)
    (line,) = [record for record in caplog.records if record.getMessage().startswith("second step locked for an hour")]
    assert line.at == "recovery codes" and "one of its signed-in sessions" in line.getMessage()


async def test_a_right_code_for_new_recovery_codes_clears_the_accounts_count(enrolled):
    _, totp = enrolled
    cookies = await _signed_in(totp)
    for host in range(40, 43):
        assert (await _new_codes(cookies, _wrong(totp), f"203.0.113.{host}")).status_code == 401
    assert await _second_step_rows() == {"second step, every address": 3}
    fresh = await _new_codes(cookies, totp.at(int(time.time()) + 30), "203.0.113.43")
    assert fresh.status_code == 200 and len(fresh.json()["recoveryCodes"]) == 10, fresh.text
    assert await _second_step_rows() == {}
