"""Passkeys (#955) against real Postgres: enrolment, a sign-in with the passkey alone, a replayed challenge, an
answer for the wrong origin or host, a removed passkey, a disabled account, the policy answered by a passkey, an
administrator's removal, the 1,023-byte credential id, and the address rules, behind a proxy too. The browser is
tests/soft_passkey.py, which answers the way `PublicKeyCredential.toJSON()` writes an answer."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
from datetime import UTC, datetime, timedelta

import httpx
import pyotp
import pytest
import pytest_asyncio
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError

from app.api.passkeys import SESSION_ONLY
from app.core import passkeys
from app.core.auth import FACTOR_VERIFICATION_WINDOW, MFA_ENROLMENT_REQUIRED, RECENT_FACTOR_REQUIRED
from app.core.database import session_for_tenant
from app.core.tenancy import OPERATIONAL_TENANT_ID
from app.models.schema import (
    Account,
    ApiToken,
    AuthIdentity,
    LoginAttempt,
    PasskeyChallenge,
    Tenant,
    UserSession,
)
from tests.soft_passkey import SoftPasskey, b64, unb64

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
    # fido2 warns where app.core.passkeys calls it in a way its next major version refuses.
    pytest.mark.filterwarnings(r"error::DeprecationWarning:app\.core\.passkeys"),
]
PASSWORD = "passkey-test-password"
ADMIN, VIEWER, OTHER = (f"passkey-{who}@example.com" for who in ("admin", "viewer", "other"))
ORIGIN = "https://passkeys.example.com"
HOST = "passkeys.example.com"
OPTIONS, SIGN_IN, MINE = "/api/auth/login/passkey/options", "/api/auth/login/passkey", "/api/auth/passkeys"
# What the client data says when the page was inside another site's, and two answers no browser signs: `topOrigin`
# is written only beside `crossOrigin: true` (WebAuthn Level 3, §5.8.1).
FRAMED = ({"cross_origin": True}, {"cross_origin": True, "top_origin": "https://portal.example.net"})
TOP_ALONE = ({"top_origin": "https://portal.example.net"}, {"cross_origin": None, "top_origin": ORIGIN})


async def _set_policy(word: str) -> None:
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        await db.execute(update(Tenant).where(Tenant.id == OPERATIONAL_TENANT_ID).values(mfa_required=word))
        await db.commit()


@pytest_asyncio.fixture(loop_scope="session")
async def people(tenant_ready):
    """An admin, a viewer and a second admin this file owns, active, with no passkey, code, session, token or
    lockout, and the policy off: before and after."""
    from app.core.bootstrap import create_account

    async def reset() -> dict[str, str]:
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
            ids = {}
            for email, role in ((ADMIN, "admin"), (VIEWER, "viewer"), (OTHER, "admin")):
                account = (await db.execute(select(Account).where(Account.email == email))).scalars().first()
                if account is None:
                    account, _ = await create_account(db, email=email, display_name=email, password=PASSWORD, roles=(role,))
                account.status, account.is_break_glass, ids[email] = "active", False, account.id
            # Sessions point at the identity they were minted through, so they go first.
            await db.execute(delete(UserSession).where(UserSession.account_id.in_(ids.values())))
            await db.execute(delete(ApiToken).where(ApiToken.account_id.in_(ids.values())))
            mine = AuthIdentity.account_id.in_(ids.values()), AuthIdentity.provider.in_((passkeys.PROVIDER, "totp"))
            await db.execute(delete(AuthIdentity).where(*mine))
            await db.execute(delete(LoginAttempt).where(LoginAttempt.identifier.in_(ids)))
            await db.execute(delete(PasskeyChallenge).where(PasskeyChallenge.account_id.in_(ids.values())))
            await db.commit()
        await _set_policy("off")
        return ids

    yield await reset()
    await reset()


@pytest.fixture
def audited() -> list[dict]:
    from app.core.audit import SYSTEM_AUDIT_KEY, _audit_logger

    captured: list[dict] = []
    handler = logging.Handler()
    handler.emit = lambda record: captured.append(json.loads(record.getMessage()))
    loggers = [_audit_logger(str(OPERATIONAL_TENANT_ID)), _audit_logger(SYSTEM_AUDIT_KEY)]
    for tenant_logger in loggers:
        tenant_logger.addHandler(handler)
    yield captured
    for tenant_logger in loggers:
        tenant_logger.removeHandler(handler)


def _client(base: str = ORIGIN, **transport) -> httpx.AsyncClient:
    from app.main import app

    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, **transport), base_url=base)


async def _sign_in(client: httpx.AsyncClient, email: str, password: str = PASSWORD) -> httpx.Response:
    answer = await client.post("/api/auth/login", json={"email": email, "password": password})
    client.headers["X-CSRF-Token"] = client.cookies.get("loon_csrf", "")
    return answer


async def _add(client: httpx.AsyncClient, key: SoftPasskey, name: str = "MacBook Pro", **create) -> httpx.Response:
    options = await client.post(f"{MINE}/options", json={"currentPassword": PASSWORD})
    assert options.status_code == 200, options.text
    answer = key.create(options.json()["publicKey"], origin=create.pop("origin", ORIGIN), **create)
    return await client.post(MINE, json={"name": name, "credential": answer})


async def _enrolled(
    email: str, key: SoftPasskey | None = None, base: str = ORIGIN, *, existing: SoftPasskey | None = None
) -> tuple[SoftPasskey, str]:
    """Add a passkey, signing in with an existing one when adding a spare."""
    key = key or SoftPasskey()
    async with _client(base) as client:
        signed = await _passkey_sign_in(client, existing, base) if existing else await _sign_in(client, email)
        assert signed.status_code == 200
        added = await _add(client, key, origin=base)
        assert added.status_code == 201, added.text
        await client.post("/api/auth/logout")
    return key, added.json()["id"]


async def _passkey_sign_in(client: httpx.AsyncClient, key: SoftPasskey, origin: str = ORIGIN, **answer) -> httpx.Response:
    options = await client.post(OPTIONS)
    assert options.status_code == 200, options.text
    response = await client.post(SIGN_IN, json={"credential": key.get(options.json()["publicKey"], origin=origin, **answer)})
    client.headers["X-CSRF-Token"] = client.cookies.get("loon_csrf", "")
    return response


async def _sessions(account_id: str) -> list[UserSession]:
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        found = await db.execute(select(UserSession).where(UserSession.account_id == account_id).order_by(UserSession.created_at))
        return list(found.scalars().all())


# --- enrolment and the sign-in it makes possible -----------------------------------------------------------


async def test_add_a_passkey_with_the_password_then_sign_in_with_the_passkey_alone(people, audited):
    key = SoftPasskey()
    async with _client() as client:
        assert (await _sign_in(client, ADMIN)).status_code == 200
        assert (await client.get(MINE)).json() == []
        public = (await client.post(f"{MINE}/options", json={"currentPassword": PASSWORD})).json()["publicKey"]
        assert public["rp"] == {"name": "LoonInspect", "id": HOST}
        assert (unb64(public["user"]["id"]), public["user"]["name"]) == (people[ADMIN].encode(), ADMIN)
        selection = {"residentKey": "required", "requireResidentKey": True, "userVerification": "required"}
        assert public["authenticatorSelection"] == selection
        assert (public["attestation"], public["timeout"], public["excludeCredentials"]) == ("none", 300_000, [])
        assert [param["alg"] for param in public["pubKeyCredParams"]] == [-7, -8, -257]
        added = await client.post(MINE, json={"name": "  MacBook   Pro ", "credential": key.create(public, origin=ORIGIN)})
        assert added.status_code == 201, added.text
        body = added.json()
        assert (body["name"], body["host"], body["lastUsedAt"]) == ("MacBook Pro", HOST, None)
        assert (await client.get(MINE)).json() == [body]
        await client.post("/api/auth/logout")

    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        row = await db.get(AuthIdentity, body["id"])
        stored = (row.provider, row.subject, row.credential_id, row.sign_count, row.rp_id, row.secret_hash)
        assert stored == (passkeys.PROVIDER, hashlib.sha256(key.credential_id).hexdigest(), key.credential_id, 0, HOST, None)
        # What the browser said it can reach the passkey over, the transports this code knows of; synced, so both flags.
        assert (row.transports, row.backup_eligible, row.backed_up) == (["hybrid", "internal"], True, True)
    # The password session that added it proved the device and the person just then.
    assert [s.auth_method for s in await _sessions(people[ADMIN])] == [passkeys.METHOD_ADDED]

    async with _client() as client:
        signed = await _passkey_sign_in(client, key)
        assert signed.status_code == 200, signed.text
        assert (signed.json()["email"], signed.json()["mfaEnrolmentRequired"]) == (ADMIN, False)
        assert (await client.get("/api/auth/me")).status_code == 200
        assert (await client.get(MINE)).json()[0]["lastUsedAt"] is not None
        # A second registration excludes the passkey this account already has here, and the same one is not added twice.
        again = (await client.post(f"{MINE}/options", json={"currentPassword": PASSWORD})).json()["publicKey"]
        assert [descriptor["id"] for descriptor in again["excludeCredentials"]] == [b64(key.credential_id)]
        twice = await client.post(MINE, json={"name": "Again", "credential": key.create(again, origin=ORIGIN)})
        assert (twice.status_code, twice.json()["detail"]) == (409, passkeys.ALREADY_ADDED)
    newest = (await _sessions(people[ADMIN]))[-1]
    assert (newest.auth_method, newest.identity_id) == (passkeys.METHOD, body["id"])

    trail = [(r["action"], r["actor_label"], r["metadata"]) for r in audited if r["action"].startswith("auth.passkey")]
    assert trail == [
        ("auth.passkey.added", ADMIN, {"email": ADMIN, "passkey_id": body["id"], "name": "MacBook Pro", "host": HOST})
    ]
    signed_in = [r["metadata"] for r in audited if r["action"] == "auth.login.succeeded"]
    assert [(m["auth_method"], m.get("passkey_id")) for m in signed_in][-1] == (passkeys.METHOD, body["id"])


async def test_a_challenge_is_accepted_once_and_a_replayed_answer_signs_nobody_in(people):
    key, _ = await _enrolled(ADMIN)
    async with _client() as first:
        options = (await first.post(OPTIONS)).json()["publicKey"]
        challenge_row = hashlib.sha256(unb64(options["challenge"])).hexdigest()
        # The challenge is a row in the database, not something this process remembers.
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
            assert (await db.get(PasskeyChallenge, challenge_row)).purpose == passkeys.SIGN_IN
        answer = key.get(options, origin=ORIGIN)
        assert (await first.post(SIGN_IN, json={"credential": answer})).status_code == 200
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        assert await db.get(PasskeyChallenge, challenge_row) is None
    async with _client() as replay:
        again = await replay.post(SIGN_IN, json={"credential": answer})
        assert (again.status_code, again.json()["detail"]) == (401, passkeys.SPENT[passkeys.SIGN_IN])
        assert "loon_session" not in replay.cookies

    # Two copies of one answer at once, each on its own connection: exactly one session.
    async with _client() as fetch:
        racing = key.get((await fetch.post(OPTIONS)).json()["publicKey"], origin=ORIGIN)
    before = len(await _sessions(people[ADMIN]))
    async with _client() as one, _client() as two:
        answers = await asyncio.gather(*(c.post(SIGN_IN, json={"credential": racing}) for c in (one, two)))
    assert sorted(a.status_code for a in answers) == [200, 401]
    assert len(await _sessions(people[ADMIN])) == before + 1


async def test_an_answer_for_another_origin_or_host_or_without_verification_is_refused_in_words(people, audited):
    key, _ = await _enrolled(ADMIN)
    async with _client() as client:
        foreign = await _passkey_sign_in(client, key, origin="https://evil.example.com")
        assert (foreign.status_code, foreign.json()["detail"]) == (
            401,
            passkeys.signed_origin_refusal("https://evil.example.com", ORIGIN),
        )
        assert "https://evil.example.com" in foreign.json()["detail"] and ORIGIN in foreign.json()["detail"]
        elsewhere = await _passkey_sign_in(client, key, rp_id="evil.example.com")
        assert (elsewhere.status_code, elsewhere.json()["detail"]) == (401, passkeys.NOT_ACCEPTED)
        unverified = await _passkey_sign_in(client, key, verified=False)
        assert (unverified.status_code, unverified.json()["detail"]) == (401, passkeys.NOT_VERIFIED)
        for junk in ({}, {"id": "AA", "rawId": "AA"}, {"id": "!", "rawId": "!", "response": {"clientDataJSON": "e30"}}):
            unread = await client.post(SIGN_IN, json={"credential": junk})
            assert (unread.status_code, unread.json()["detail"]) == (400, passkeys.UNREADABLE)
        assert "loon_session" not in client.cookies
    reasons = [r["metadata"]["reason"] for r in audited if r["action"] == "auth.passkey.refused"]
    assert reasons[:3] == ["origin_mismatch", "not_accepted", "not_verified"]


async def test_a_sign_in_answered_inside_another_sites_page_is_refused(people):
    key, _ = await _enrolled(ADMIN)
    async with _client() as client:
        for framing in FRAMED:
            # Before anything else the answer says is weighed: one without verification gets the same sentence.
            for verified in (True, False):
                refused = await _passkey_sign_in(client, key, verified=verified, **framing)
                assert (refused.status_code, refused.json().get("detail")) == (400, passkeys.UNREADABLE), framing
        for framing in TOP_ALONE:
            refused = await _passkey_sign_in(client, key, **framing)
            assert (refused.status_code, refused.json().get("detail")) == (401, passkeys.NOT_ACCEPTED), framing
        assert "loon_session" not in client.cookies
        # The framing alone was refused: the same key signs in from the page itself, `crossOrigin` written or not.
        for unframed in ({"cross_origin": False}, {"cross_origin": None}):
            assert (await _passkey_sign_in(client, key, **unframed)).status_code == 200, unframed


async def test_a_registration_answered_inside_another_sites_page_is_refused(people):
    async with _client() as client:
        await _sign_in(client, ADMIN)
        # One without verification too: it has a sentence of its own, and the framing is refused before it is reached.
        answers = [{"verified": verified, **framing} for framing in FRAMED for verified in (True, False)]
        for framing in (*answers, *TOP_ALONE):
            refused = await _add(client, SoftPasskey(), **framing)
            assert (refused.status_code, refused.json().get("detail")) == (400, passkeys.UNREADABLE), framing
        assert (await client.get(MINE)).json() == []
        assert (await _add(client, SoftPasskey(), cross_origin=None)).status_code == 201


async def test_registration_refuses_another_host_no_verification_and_a_challenge_from_another_session(people):
    async with _client() as asker, _client() as elsewhere:
        await _sign_in(asker, ADMIN)
        await _sign_in(elsewhere, ADMIN)
        wrong = (({"rp_id": "evil.example.com"}, passkeys.OTHER_HOST), ({"verified": False}, passkeys.NOT_VERIFIED))
        for create, sentence in wrong:
            refused = await _add(asker, SoftPasskey(), **create)
            assert (refused.status_code, refused.json()["detail"]) == (409, sentence)
        public = (await asker.post(f"{MINE}/options", json={"currentPassword": PASSWORD})).json()["publicKey"]
        answer = SoftPasskey().create(public, origin=ORIGIN)
        stolen = await elsewhere.post(MINE, json={"name": "Stolen", "credential": answer})
        assert (stolen.status_code, stolen.json()["detail"]) == (409, passkeys.SPENT[passkeys.REGISTER])
        # The refused answer spent the challenge: the session that asked starts again too.
        assert (await asker.post(MINE, json={"name": "Late", "credential": answer})).status_code == 409
        for name in ("   ", "x" * (passkeys.MAX_NAME_LENGTH + 1)):
            unnamed = await _add(asker, SoftPasskey(), name=name)
            assert (unnamed.status_code, unnamed.json()["detail"]) == (422, passkeys.NAME_REQUIRED)
        assert (await asker.get(MINE)).json() == []


async def test_a_registration_answer_with_no_credential_in_it_is_refused_in_words_not_a_500(people):
    """Authenticator data present and verified but carrying no credential (its AT flag unset) made no passkey. fido2
    only asserts that a registration has one, so the answer is refused before fido2 sees it, in the unreadable
    answer's sentence."""
    async with _client() as client:
        await _sign_in(client, ADMIN)
        refused = await _add(client, SoftPasskey(), attested=False)
        assert (refused.status_code, refused.json()["detail"]) == (400, passkeys.UNREADABLE)
        assert (await client.get(MINE)).json() == []
        # It spent its challenge, as a refused answer does, and nothing else: the next answer adds its passkey.
        assert (await _add(client, SoftPasskey())).status_code == 201


async def test_a_key_of_a_kind_the_challenge_did_not_offer_is_refused_in_its_own_words(people):
    """A P-384 key (COSE -35) answering a challenge that offered ES256, EdDSA and RS256 only. Since fido2 2.3,
    `register_complete` refuses such a key with a ValueError, so the app checks the algorithm before fido2 does,
    or the answer would get the unreadable sentence instead of the unsupported-key one."""
    async with _client() as client:
        await _sign_in(client, ADMIN)
        refused = await _add(client, SoftPasskey(p384=True))
        assert (refused.status_code, refused.json()["detail"]) == (409, passkeys.UNSUPPORTED_KEY)
        assert (await client.get(MINE)).json() == []
        assert (await _add(client, SoftPasskey())).status_code == 201


async def test_adding_a_passkey_wants_the_current_password_which_shares_the_lockout_a_passkey_does_not(people):
    key, _ = await _enrolled(ADMIN)
    async with _client() as client:
        await _sign_in(client, ADMIN)
        for _ in range(5):
            wrong = await client.post(f"{MINE}/options", json={"currentPassword": "not-the-password"})
            assert (wrong.status_code, wrong.json()["detail"]) == (401, "Current password is incorrect")
        locked = await client.post(f"{MINE}/options", json={"currentPassword": PASSWORD})
        assert (locked.status_code, locked.json()["detail"]) == (429, "Too many failed attempts. Try again later.")
    async with _client() as client:
        assert (await _sign_in(client, ADMIN)).status_code == 429
        # A signature over a fresh challenge is not a guess: the lockout neither holds a passkey back nor counts its refusals.
        assert (await _passkey_sign_in(client, key, verified=False)).status_code == 401
        assert (await _passkey_sign_in(client, key)).status_code == 200
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        attempt = (await db.execute(select(LoginAttempt).where(LoginAttempt.identifier == ADMIN))).scalars().one()
        assert attempt.failure_count == 5


async def test_a_bearer_token_lists_passkeys_but_never_adds_or_removes_one(people):
    _, passkey_id = await _enrolled(ADMIN)
    async with _client() as client:
        await _sign_in(client, ADMIN)
        token = (await client.post("/api/auth/tokens", json={"name": "passkey-probe"})).json()["token"]
    async with _client() as bearer:
        bearer.headers["Authorization"] = f"Bearer {token}"
        assert [row["id"] for row in (await bearer.get(MINE)).json()] == [passkey_id]
        for refused in (
            await bearer.post(f"{MINE}/options", json={"currentPassword": PASSWORD}),
            await bearer.post(MINE, json={"name": "Token", "credential": {}}),
            await bearer.delete(f"{MINE}/{passkey_id}"),
        ):
            assert (refused.status_code, refused.json()["detail"]) == (403, SESSION_ONLY)


# --- the challenge route, and the address it is asked at ---------------------------------------------------


async def test_the_sign_in_challenge_takes_no_email_and_answers_every_caller_alike(people):
    await _enrolled(ADMIN)
    async with _client() as anonymous, _client() as signed_in:
        await _sign_in(signed_in, ADMIN)
        answers = [
            (await anonymous.post(OPTIONS)).json(),
            (await anonymous.post(OPTIONS, json={"email": ADMIN})).json(),
            (await anonymous.post(OPTIONS, json={"email": "nobody-here@example.com"})).json(),
            (await signed_in.post(OPTIONS)).json(),
        ]
    challenges = {answer["publicKey"].pop("challenge") for answer in answers}
    assert len(challenges) == 4
    assert all(answer == {"publicKey": {"timeout": 300_000, "rpId": HOST, "userVerification": "required"}} for answer in answers)


@pytest.mark.parametrize(
    ("base", "sentence"),
    [
        ("http://10.0.0.5:8001", passkeys.ip_address_refusal),
        ("http://127.0.0.1:8001", passkeys.ip_address_refusal),
        ("http://[::1]:8001", passkeys.ip_address_refusal),
        ("https://192.0.2.7", passkeys.ip_address_refusal),
        ("http://inspect.corp.example:8001", passkeys.plain_http_refusal),
        ("http://looninspect.test:8001", passkeys.plain_http_refusal),
    ],
)
async def test_no_challenge_at_an_ip_address_or_over_plain_http_off_localhost(people, base, sentence):
    async with _client(base) as client:
        refused = await client.post(OPTIONS)
    expected = sentence(passkeys.parse_origin(base))
    assert (refused.status_code, refused.json()["detail"]) == (409, expected)
    # The sentence names the address the page was reached at, and what to open instead.
    assert passkeys.parse_origin(base).origin in expected and "localhost" in expected


async def test_a_host_header_longer_than_a_host_name_can_be_is_refused_in_words_not_a_500(people):
    """No browser sends one, and the challenge's `rp_id` column could not hold it: refused before a row is written."""
    too_long = ".".join(["a" * 63] * 4) + ".localhost:8001"
    async with _client("http://localhost:8001") as client:
        refused = await client.post(OPTIONS, headers={"Host": too_long})
    assert (refused.status_code, refused.json()["detail"]) == (400, passkeys.NO_ADDRESS)


@pytest.mark.parametrize("base", ["http://localhost:8001", "http://looninspect.localhost:8001", "https://inspect.corp.example"])
async def test_localhost_over_plain_http_and_any_https_host_name_get_a_challenge(people, base):
    async with _client(base) as client:
        answer = await client.post(OPTIONS, headers={"Origin": base})
    assert answer.status_code == 200, answer.text
    assert answer.json()["publicKey"]["rpId"] == passkeys.parse_origin(base).host


async def test_behind_a_proxy_the_signed_origin_is_the_one_expected_and_a_refusal_names_both(people):
    from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

    from app.main import app

    proxied = ProxyHeadersMiddleware(app, trusted_hosts="127.0.0.1")
    browser = "https://inspect.corp.example"
    key, _ = await _enrolled(ADMIN, base=browser)
    forwarded = {"X-Forwarded-Proto": "https", "Origin": browser}

    def through(peer: str) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=proxied, client=(peer, 40000)), base_url="http://inspect.corp.example"
        )

    # A proxy FORWARDED_ALLOW_IPS names terminated HTTPS and passed the Host through: the passkey signs in.
    async with through("127.0.0.1") as client:
        options = (await client.post(OPTIONS, headers=forwarded)).json()["publicKey"]
        answer = key.get(options, origin=browser)
        assert (await client.post(SIGN_IN, json={"credential": answer}, headers=forwarded)).status_code == 200
    # The same request from a peer it does not name: X-Forwarded-Proto is not believed, and both addresses are named.
    async with through("10.1.2.3") as client:
        refused = await client.post(OPTIONS, headers=forwarded)
    assert (refused.status_code, refused.json()["detail"]) == (
        409,
        passkeys.proxy_refusal(browser, "http://inspect.corp.example"),
    )
    # A proxy that rewrote the Host header on the way.
    async with _client("https://looninspect-app:8001") as client:
        rewritten = await client.post(OPTIONS, headers={"Origin": browser})
    assert rewritten.json()["detail"] == passkeys.proxy_refusal(browser, "https://looninspect-app:8001")


# --- removal, a disabled account, the policy -------------------------------------------------------------


async def test_a_removed_passkey_signs_nobody_in_and_the_sessions_it_signed_in_end(people, audited):
    phone_key, laptop_key = SoftPasskey(), SoftPasskey()
    async with _client() as owner:
        await _sign_in(owner, ADMIN)
        phone = (await _add(owner, phone_key, name="Phone")).json()["id"]
        assert (await _passkey_sign_in(owner, phone_key)).status_code == 200
        assert (await _add(owner, laptop_key, name="Laptop")).status_code == 201
        assert (await _passkey_sign_in(owner, laptop_key)).status_code == 200
        async with _client() as on_phone, _client() as on_laptop, _client() as viewer:
            assert (await _passkey_sign_in(on_phone, phone_key)).status_code == 200
            assert (await _passkey_sign_in(on_laptop, laptop_key)).status_code == 200
            await _sign_in(viewer, VIEWER)
            # Not the viewer's: answered as a passkey nobody holds.
            assert (await viewer.delete(f"{MINE}/{phone}")).json() == {"detail": "Passkey not found"}
            assert (await owner.delete(f"{MINE}/{phone}")).status_code == 204
            assert (await on_phone.get("/api/auth/me")).status_code == 401
            assert (await on_laptop.get("/api/auth/me")).status_code == 200
            assert (await owner.get("/api/auth/me")).status_code == 200
        assert [row["name"] for row in (await owner.get(MINE)).json()] == ["Laptop"]
        assert (await owner.delete(f"{MINE}/{phone}")).status_code == 404
    async with _client() as client:
        refused = await _passkey_sign_in(client, phone_key)
        assert (refused.status_code, refused.json()["detail"]) == (401, passkeys.NOT_ACCEPTED)
    removed = [r["metadata"] for r in audited if r["action"] == "auth.passkey.removed"]
    assert removed == [{"email": ADMIN, "passkey_id": phone, "name": "Phone", "host": HOST, "by_administrator": False}]


async def test_a_disabled_accounts_passkey_is_refused_exactly_as_one_nobody_holds(people):
    key, _ = await _enrolled(VIEWER)
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        await db.execute(update(Account).where(Account.id == people[VIEWER]).values(status="disabled"))
        await db.commit()
    async with _client() as client:
        disabled = await _passkey_sign_in(client, key)
        stranger = await _passkey_sign_in(client, SoftPasskey())
    assert disabled.status_code == stranger.status_code == 401
    assert disabled.content == stranger.content
    assert disabled.json() == {"detail": passkeys.NOT_ACCEPTED}


@pytest.mark.parametrize("break_glass", [False, True])
async def test_passkey_setup_uses_the_current_factors_under_optional_enrolment(people, break_glass):
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        await db.execute(update(Account).where(Account.id == people[ADMIN]).values(is_break_glass=break_glass))
        await db.commit()
    async with _client() as first, _client() as other:
        for client in (first, other):
            assert (await _sign_in(client, ADMIN)).status_code == 200
        options = await first.post(f"{MINE}/options", json={"currentPassword": PASSWORD})
        assert options.status_code == 200
        enrol = await other.post("/api/auth/mfa/enrol")
        confirmed = await other.post("/api/auth/mfa/confirm", json={"code": pyotp.TOTP(enrol.json()["secret"]).now()})
        assert confirmed.status_code == 200
        answer = SoftPasskey().create(options.json()["publicKey"], origin=ORIGIN)
        saved = await first.post(MINE, json={"name": "Spare", "credential": answer})
        assert (saved.status_code, saved.json()["detail"]) == (403, RECENT_FACTOR_REQUIRED)
        again = await first.post(f"{MINE}/options", json={"currentPassword": PASSWORD})
        assert (again.status_code, again.json()["detail"]) == (403, RECENT_FACTOR_REQUIRED)
        assert (await first.get(MINE)).json() == []


async def test_password_change_checks_for_recent_sign_in_with_an_existing_factor(people, audited):
    key, _ = await _enrolled(VIEWER)
    async with _client() as owner:
        assert (await _sign_in(owner, VIEWER)).status_code == 200
        request = {"currentPassword": PASSWORD, "newPassword": PASSWORD}
        refused = await owner.post("/api/auth/change-password", json=request)
        assert refused.status_code == 403
        assert refused.json()["detail"] == RECENT_FACTOR_REQUIRED
        reasons = [r["metadata"]["reason"] for r in audited if r["action"] == "account.password.changed"]
        assert reasons == ["recent_factor_required"]
        assert (await _passkey_sign_in(owner, key)).status_code == 200
        assert (await owner.post("/api/auth/change-password", json=request)).status_code == 204


async def test_password_change_respects_the_sign_in_wait_and_records_it(people, audited, monkeypatch):
    from app.api import auth as auth_api

    monkeypatch.setattr(auth_api, "_LOCKOUT_THRESHOLD", 1)
    async with _client() as owner:
        assert (await _sign_in(owner, VIEWER)).status_code == 200
        request = {"currentPassword": "incorrect", "newPassword": PASSWORD}
        assert (await owner.post("/api/auth/change-password", json=request)).status_code == 401
        request["currentPassword"] = PASSWORD
        assert (await owner.post("/api/auth/change-password", json=request)).status_code == 429
        assert (await _sign_in(owner, VIEWER)).status_code == 429
    reasons = [r["metadata"]["reason"] for r in audited if r["action"] == "account.password.changed"]
    assert reasons == ["current_password_incorrect", "locked"]


async def test_mandatory_mfa_allows_a_held_session_to_add_only_its_first_factor(people):
    key, _ = await _enrolled(VIEWER)
    await _set_policy("everyone")
    async with _client() as client:
        signed = await _passkey_sign_in(client, key)
        assert signed.json()["mfaEnrolmentRequired"] is False
        assert (await client.get("/api/devices?pageSize=1")).status_code == 200
    async with _client() as client:
        # Holding a passkey is not using one: the policy asks how this session signed in.
        assert (await _sign_in(client, VIEWER)).json()["mfaEnrolmentRequired"] is True
        assert (await client.get("/api/devices?pageSize=1")).json() == {"detail": MFA_ENROLMENT_REQUIRED}
        assert (await client.get(MINE)).status_code == 200
        refused = await client.post(f"{MINE}/options", json={"currentPassword": PASSWORD})
        assert (refused.status_code, refused.json()["detail"]) == (403, RECENT_FACTOR_REQUIRED)
        assert (await client.post("/api/auth/mfa/enrol")).status_code == 403
        assert (await client.get("/api/auth/me")).json()["mfaEnrolmentRequired"] is True
    async with _client() as client:
        # An account with nothing yet: its first passkey, added in the held session, is its way in.
        assert (await _sign_in(client, OTHER)).json()["mfaEnrolmentRequired"] is True
        assert (await _add(client, SoftPasskey(), name="First")).status_code == 201
        assert (await client.get("/api/devices?pageSize=1")).status_code == 200


async def test_existing_passkey_proof_expires_between_options_and_save(people):
    key, original_id = await _enrolled(ADMIN)
    await _set_policy("admins")
    async with _client() as client:
        assert (await _passkey_sign_in(client, key)).status_code == 200
        assert (await _add(client, SoftPasskey(), name="Spare")).status_code == 201
        options = await client.post(f"{MINE}/options", json={"currentPassword": PASSWORD})
        assert options.status_code == 200
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
            await db.execute(
                update(UserSession)
                .where(UserSession.account_id == people[ADMIN])
                .values(factor_verified_at=datetime.now(UTC) - FACTOR_VERIFICATION_WINDOW)
            )
            await db.commit()
        credential = SoftPasskey().create(options.json()["publicKey"], origin=ORIGIN)
        refused = await client.post(MINE, json={"name": "Late", "credential": credential})
        assert (refused.status_code, refused.json()["detail"]) == (403, RECENT_FACTOR_REQUIRED)
        # Reissuing the session for a tenant carries the original proof time forward.
        switched = await client.post("/api/auth/switch-tenant", json={"tenantId": str(OPERATIONAL_TENANT_ID)})
        assert switched.status_code == 200
        client.headers["X-CSRF-Token"] = client.cookies["loon_csrf"]
        old, new = (await _sessions(people[ADMIN]))[-2:]
        assert old.revoked_at is not None and old.factor_verified_at == new.factor_verified_at
        assert (await client.post(f"{MINE}/options", json={"currentPassword": PASSWORD})).status_code == 403
        assert (await client.delete(f"{MINE}/{original_id}")).status_code == 403
        assert len((await client.get(MINE)).json()) == 2


async def test_a_newly_required_factor_is_checked_at_save(people):
    async with _client() as client:
        await _sign_in(client, VIEWER)
        options = await client.post(f"{MINE}/options", json={"currentPassword": PASSWORD})
        assert options.status_code == 200
        _, original = await _enrolled(VIEWER)
        await _set_policy("everyone")
        credential = SoftPasskey().create(options.json()["publicKey"], origin=ORIGIN)
        refused = await client.post(MINE, json={"name": "Spare", "credential": credential})
        assert (refused.status_code, refused.json()["detail"]) == (403, RECENT_FACTOR_REQUIRED)
        assert [row["id"] for row in (await client.get(MINE)).json()] == [original]


async def test_first_factor_is_decided_at_save(people):
    await _set_policy("everyone")
    async with _client() as client:
        assert (await _sign_in(client, VIEWER)).status_code == 200
        responses = [await client.post(f"{MINE}/options", json={"currentPassword": PASSWORD}) for _ in range(2)]
        credentials = [SoftPasskey().create(r.json()["publicKey"], origin=ORIGIN) for r in responses]
        answers = await asyncio.gather(*(client.post(MINE, json={"name": "First", "credential": c}) for c in credentials))
        assert sorted(r.status_code for r in answers) == [201, 403]
        assert len((await client.get(MINE)).json()) == 1


async def test_totp_confirmation_updates_only_the_session_that_proved_the_code(people):
    await _set_policy("everyone")
    async with _client() as first, _client() as second:
        for client in (first, second):
            assert (await _sign_in(client, VIEWER)).json()["mfaEnrolmentRequired"]
        enrol = await first.post("/api/auth/mfa/enrol")
        confirmed = await first.post("/api/auth/mfa/confirm", json={"code": pyotp.TOTP(enrol.json()["secret"]).now()})
        assert confirmed.status_code == 200
        assert (await first.get("/api/auth/me")).json()["mfaEnrolmentRequired"] is False
        assert (await second.get("/api/auth/me")).json()["mfaEnrolmentRequired"] is True
        challenge = (await _sign_in(second, VIEWER)).json()["challenge"]
        signed = await second.post(
            "/api/auth/login/mfa", json={"challenge": challenge, "code": confirmed.json()["recoveryCodes"][0]}
        )
        assert signed.status_code == 200
        assert (await second.get("/api/auth/me")).json()["mfaEnrolmentRequired"] is False


@pytest.mark.parametrize("use_recovery", [False, True])
async def test_recent_code_sign_in_authorizes_passkey_registration(people, use_recovery):
    await _set_policy("everyone")
    async with _client() as client:
        await _sign_in(client, VIEWER)
        enrol = await client.post("/api/auth/mfa/enrol")
        totp = pyotp.TOTP(enrol.json()["secret"])
        # Confirm the preceding accepted step so the current code is still available for sign-in.
        confirm = await client.post("/api/auth/mfa/confirm", json={"code": totp.at(datetime.now(UTC) - timedelta(seconds=30))})
        assert confirm.status_code == 200
        challenge = (await _sign_in(client, VIEWER)).json()["challenge"]
        code = confirm.json()["recoveryCodes"][0] if use_recovery else totp.now()
        signed = await client.post("/api/auth/login/mfa", json={"challenge": challenge, "code": code})
        assert signed.status_code == 200
        client.headers["X-CSRF-Token"] = client.cookies["loon_csrf"]
        assert (await _add(client, SoftPasskey())).status_code == 201


async def test_assertion_and_admin_reset_hold_the_enrolment_lock_until_the_session_write(people, monkeypatch):
    from app.api import accounts as accounts_api
    from app.api import passkeys as passkeys_api

    key, _ = await _enrolled(VIEWER)
    viewer_id = people[VIEWER]
    observed = []

    async def check_lock(operation):
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as observer:
            viewer = select(Account.id).where(Account.id == viewer_id)
            assert await observer.scalar(viewer) == viewer_id
            assert await observer.scalar(viewer.with_for_update(skip_locked=True)) is None
        observed.append(operation)

    create_session = passkeys_api.create_session
    revoke_sessions = accounts_api.revoke_all_sessions

    async def create(db, account, **kwargs):
        await check_lock("sign in")
        return await create_session(db, account, **kwargs)

    async def revoke(db, account_id):
        await check_lock("reset")
        return await revoke_sessions(db, account_id)

    monkeypatch.setattr(passkeys_api, "create_session", create)
    monkeypatch.setattr(accounts_api, "revoke_all_sessions", revoke)
    async with _client() as viewer, _client() as admin:
        assert (await _passkey_sign_in(viewer, key)).status_code == 200
        assert (await _sign_in(admin, ADMIN)).status_code == 200
        assert (await admin.delete(f"/api/accounts/{viewer_id}/passkeys")).status_code == 204
    assert observed == ["sign in", "reset"]


async def test_an_administrator_removes_every_passkey_of_another_account_and_every_session_it_has(people, audited):
    key, _ = await _enrolled(VIEWER)
    await _enrolled(VIEWER, existing=key)
    async with _client() as by_passkey, _client() as by_password, _client() as admin:
        assert (await _passkey_sign_in(by_passkey, key)).status_code == 200
        assert (await _sign_in(by_password, VIEWER)).status_code == 200
        assert (await by_password.delete(f"/api/accounts/{people[OTHER]}/passkeys")).status_code == 403
        await _sign_in(admin, ADMIN)
        counts = {row["email"]: row["passkeys"] for row in (await admin.get("/api/accounts")).json() if row["email"] in people}
        assert counts == {ADMIN: 0, VIEWER: 2, OTHER: 0}
        own = await admin.delete(f"/api/accounts/{people[ADMIN]}/passkeys")
        assert own.json()["detail"] == "You cannot remove your own passkeys here. Remove them under My Account › Passkeys."
        none = await admin.delete(f"/api/accounts/{people[OTHER]}/passkeys")
        assert (none.status_code, none.json()["detail"]) == (409, "That account has no passkeys to remove.")
        assert (await admin.delete(f"/api/accounts/{people[VIEWER]}/passkeys")).status_code == 204
        assert (await by_passkey.get("/api/auth/me")).status_code == 401
        assert (await by_password.get("/api/auth/me")).status_code == 401
        listed = {row["email"]: row["passkeys"] for row in (await admin.get("/api/accounts")).json()}
        assert listed[VIEWER] == 0
    sessions = await _sessions(people[VIEWER])
    # Every session ended, and the one the passkey signed in let go of it before its row went.
    assert all(row.revoked_at is not None for row in sessions)
    assert {row.identity_id for row in sessions if row.auth_method == passkeys.METHOD} == {None}
    async with _client() as client:
        assert (await _passkey_sign_in(client, key)).json() == {"detail": passkeys.NOT_ACCEPTED}
        assert (await _sign_in(client, VIEWER)).status_code == 200
    trail = [(r["actor_label"], r["metadata"]) for r in audited if r["action"] == "auth.passkey.removed"]
    assert trail == [(ADMIN, {"email": VIEWER, "removed": 2, "by_administrator": True})]


# --- the credential id, the counter, the sweep ------------------------------------------------------------


async def test_a_credential_id_is_kept_whole_up_to_1023_bytes_and_refused_with_a_sentence_past_it(people):
    longest = SoftPasskey(credential_id=os.urandom(passkeys.MAX_CREDENTIAL_ID_BYTES))
    async with _client() as client:
        await _sign_in(client, ADMIN)
        assert (await _add(client, longest, name="Longest")).status_code == 201
        assert (await _passkey_sign_in(client, longest)).status_code == 200
        refused = await _add(client, SoftPasskey(credential_id=os.urandom(1024)), name="Too long")
        assert (refused.status_code, refused.json()["detail"]) == (422, passkeys.too_long(1024))
        assert "1,024 bytes" in refused.json()["detail"] and "1,023" in refused.json()["detail"]
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        found = select(AuthIdentity).where(AuthIdentity.subject == passkeys.subject_for(longest.credential_id))
        row = (await db.execute(found)).scalar_one()
        assert row.credential_id == longest.credential_id and len(row.credential_id) == 1023
        # The database holds the same line: a longer id written past the route is refused there too.
        with pytest.raises(IntegrityError, match="ck_auth_identities_credential_id_length"):
            past = AuthIdentity(account_id=people[ADMIN], provider=passkeys.PROVIDER, subject="f" * 64, credential_id=b"x" * 1024)
            db.add(past)
            await db.flush()
    async with _client() as client:
        assert (await _passkey_sign_in(client, longest)).status_code == 200
        # The password identity beside it is untouched.
        await client.post("/api/auth/logout")
        assert (await _sign_in(client, ADMIN)).status_code == 200


async def test_a_security_keys_counter_has_to_climb_and_a_synced_passkeys_zero_never_does(people, audited):
    security_key, _ = await _enrolled(ADMIN, SoftPasskey(synced=False))
    synced, _ = await _enrolled(ADMIN, existing=security_key)
    async with _client() as client:
        for _ in range(2):
            assert (await _passkey_sign_in(client, security_key)).status_code == 200
            assert (await _passkey_sign_in(client, synced)).status_code == 200
        copied = await _passkey_sign_in(client, security_key, counter=security_key.counter)
        assert (copied.status_code, copied.json()["detail"]) == (401, passkeys.COUNTER)
        assert (await _passkey_sign_in(client, security_key, counter=security_key.counter + 5)).status_code == 200
    flagged = [r for r in audited if r["action"] == "auth.passkey.refused"]
    assert [(r["target_id"], r["metadata"]["reason"]) for r in flagged] == [(people[ADMIN], "counter_went_backwards")]


async def test_an_unanswered_challenge_is_swept_when_the_next_of_its_purpose_is_handed_out(people):
    stale = datetime.now(UTC) - timedelta(seconds=1)
    rows = {"a" * 64: passkeys.SIGN_IN, "b" * 64: passkeys.REGISTER}
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        for digest, purpose in rows.items():
            await db.execute(delete(PasskeyChallenge).where(PasskeyChallenge.challenge_hash == digest))
            when = {"created_at": stale, "expires_at": stale}
            db.add(PasskeyChallenge(challenge_hash=digest, purpose=purpose, rp_id=HOST, origin=ORIGIN, **when))
        await db.commit()
    async with _client() as client:
        assert (await client.post(OPTIONS)).status_code == 200
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        assert await db.get(PasskeyChallenge, "a" * 64) is None
        assert await db.get(PasskeyChallenge, "b" * 64) is not None
        await db.execute(delete(PasskeyChallenge).where(PasskeyChallenge.challenge_hash == "b" * 64))
        await db.commit()


# --- the credential generation, the session-only writes and the second step's budgets (main's #1102) ------


async def _contain(admin: httpx.AsyncClient, owner: httpx.AsyncClient, account_id: str, how: str) -> httpx.Response:
    """One containment, by an administrator's browser or by the owner's own verified session. The password is set
    to the one it was, so the next test signs in as before: what ends credentials is the act, not the new value."""
    if how == "disable":
        return await admin.patch(f"/api/accounts/{account_id}", json={"status": "disabled"})
    if how == "reset":
        return await admin.post(f"/api/accounts/{account_id}/reset-password", json={"newPassword": PASSWORD})
    return await owner.post("/api/auth/change-password", json={"currentPassword": PASSWORD, "newPassword": PASSWORD})


async def _generations(account_id: str) -> tuple[int, dict[str, int]]:
    """The account's credential generation, and each live passkey session's."""
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        account = await db.scalar(select(Account.credential_generation).where(Account.id == account_id))
        rows = await db.execute(
            select(UserSession.id, UserSession.credential_generation).where(
                UserSession.account_id == account_id,
                UserSession.auth_method == passkeys.METHOD,
                UserSession.revoked_at.is_(None),
            )
        )
        return account, dict(rows.all())


async def test_a_passkey_sign_in_mints_its_session_under_the_accounts_generation_and_is_refused_past_it(people):
    key, _ = await _enrolled(VIEWER)
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        await db.execute(update(Account).where(Account.id == people[VIEWER]).values(credential_generation=7))
        await db.commit()
    async with _client() as client:
        assert (await _passkey_sign_in(client, key)).status_code == 200
        account, sessions = await _generations(people[VIEWER])
        assert account == 7 and list(sessions.values()) == [7]
        assert (await client.get("/api/auth/me")).status_code == 200
        # Moved on without touching the row, as a containment committing while this session was written would leave it.
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
            await db.execute(update(Account).where(Account.id == people[VIEWER]).values(credential_generation=8))
            await db.commit()
        assert (await client.get("/api/auth/me")).status_code == 401
        assert (await client.post(f"{MINE}/options", json={"currentPassword": PASSWORD})).status_code == 401


@pytest.mark.parametrize("how", ["disable", "reset", "change"])
async def test_a_disable_a_reset_and_a_password_change_end_a_passkey_session(people, how):
    key, _ = await _enrolled(VIEWER)
    async with _client() as by_passkey, _client() as admin, _client() as owner:
        assert (await _passkey_sign_in(by_passkey, key)).status_code == 200
        assert (await _sign_in(admin, ADMIN)).status_code == 200
        assert (await _passkey_sign_in(owner, key)).status_code == 200
        before, _ = await _generations(people[VIEWER])
        contained = await _contain(admin, owner, people[VIEWER], how)
        assert contained.status_code in (200, 204), contained.text
        assert (await by_passkey.get("/api/auth/me")).status_code == 401
        if how == "change":
            assert (await owner.post("/api/auth/logout")).status_code == 204
        after, live = await _generations(people[VIEWER])
        assert after == before + 1 and live == {}
        if how == "disable":
            # Re-enabled, the account does not bring back what the disable ended.
            assert (await admin.patch(f"/api/accounts/{people[VIEWER]}", json={"status": "active"})).status_code == 200
            assert (await by_passkey.get("/api/auth/me")).status_code == 401
        async with _client() as again:
            if how == "reset":
                # A reset removes the passkeys too (ruled 2026-12-09): the next sign-in is the new password.
                refused = await _passkey_sign_in(again, key)
                assert (refused.status_code, refused.json()["detail"]) == (401, passkeys.NOT_ACCEPTED)
                return
            # A disable or a password change leaves the passkey: it signs in afresh, under the new generation.
            assert (await _passkey_sign_in(again, key)).status_code == 200
            assert list((await _generations(people[VIEWER]))[1].values()) == [after]


async def test_a_password_change_from_a_passkey_session_carries_that_session_forward(people):
    key, _ = await _enrolled(VIEWER)
    async with _client() as by_passkey, _client() as by_password:
        assert (await _passkey_sign_in(by_passkey, key)).status_code == 200
        assert (await _sign_in(by_password, VIEWER)).status_code == 200
        changed = await by_passkey.post("/api/auth/change-password", json={"currentPassword": PASSWORD, "newPassword": PASSWORD})
        assert changed.status_code == 204, changed.text
        assert (await by_passkey.get("/api/auth/me")).status_code == 200
        assert (await by_password.get("/api/auth/me")).status_code == 401


@pytest.mark.parametrize("how", ["disable", "reset", "change"])
async def test_a_containment_that_waits_on_a_passkey_sign_in_ends_the_session_it_mints(people, monkeypatch, how):
    """In flight: the signature is checked and the account row locked before the containment starts, and the
    session is written after it began. The containment waits on that lock, then ends what the sign-in wrote."""
    from sqlalchemy import text

    from app.api import passkeys as passkeys_api

    key, _ = await _enrolled(VIEWER)
    create_session = passkeys_api.create_session
    async with _client() as by_passkey, _client() as admin, _client() as owner:
        assert (await _sign_in(admin, ADMIN)).status_code == 200
        assert (await _passkey_sign_in(owner, key)).status_code == 200
        pending: list[asyncio.Task] = []

        async def create(db, account, **kwargs):
            pending.append(asyncio.create_task(_contain(admin, owner, people[VIEWER], how)))
            for _ in range(500):
                async with session_for_tenant(OPERATIONAL_TENANT_ID) as observer:
                    waiting = await observer.scalar(
                        text(
                            "SELECT count(*) FROM pg_stat_activity"
                            " WHERE wait_event_type = 'Lock' AND datname = current_database()"
                        )
                    )
                if waiting:
                    break
                await asyncio.sleep(0.01)
            else:
                pytest.fail(f"the {how} never waited on the account row the passkey sign-in holds")
            return await create_session(db, account, **kwargs)

        monkeypatch.setattr(passkeys_api, "create_session", create)
        assert (await _passkey_sign_in(by_passkey, key)).status_code == 200
        contained = await pending[0]
        assert contained.status_code in (200, 204), contained.text
        assert (await by_passkey.get("/api/auth/me")).status_code == 401
        if how == "change":
            assert (await owner.post("/api/auth/logout")).status_code == 204
        assert (await _generations(people[VIEWER]))[1] == {}


async def test_no_token_removes_another_accounts_passkeys_and_each_passkey_write_refusal_is_audited(people, audited):
    from app.api.accounts import SESSION_ONLY as ACCOUNTS_SESSION_ONLY

    _, passkey_id = await _enrolled(VIEWER)
    async with _client() as admin:
        await _sign_in(admin, ADMIN)
        token = (await admin.post("/api/auth/tokens", json={"name": "passkey-admin-probe"})).json()["token"]
    async with _client() as bearer:
        bearer.headers["Authorization"] = f"Bearer {token}"
        removed = await bearer.delete(f"/api/accounts/{people[VIEWER]}/passkeys")
        assert (removed.status_code, removed.json()["detail"]) == (403, ACCOUNTS_SESSION_ONLY)
        own = await bearer.post(f"{MINE}/options", json={"currentPassword": PASSWORD})
        assert (own.status_code, own.json()["detail"]) == (403, SESSION_ONLY)
    async with _client() as owner:
        await _sign_in(owner, VIEWER)
        assert [row["id"] for row in (await owner.get(MINE)).json()] == [passkey_id]
    denied = [(r["target_id"], r["metadata"]) for r in audited if r["action"] == "authz.denied"]
    assert denied == [
        (f"/api/accounts/{people[VIEWER]}/passkeys", {"method": "DELETE", "reason": "session_only"}),
        (f"{MINE}/options", {"method": "POST", "reason": "session_only"}),
    ]


async def test_a_passkey_sign_in_is_not_held_by_a_locked_second_step_and_leaves_its_counts(people):
    """The second step's budgets (docs/auth-design.md §4.6) slow guesses at a code. A passkey's answer is not one:
    it signs in while they hold, it proves the factor a factor change asks for, and it clears none of their rows,
    which would hand whoever is running them up a fresh budget each time the owner signs in."""
    from app.api.auth import _EVERY_ADDRESS, _SECOND_STEP_ACCOUNT_BUDGET

    key, _ = await _enrolled(VIEWER)
    async with _client() as client:
        assert (await _passkey_sign_in(client, key)).status_code == 200
        totp = pyotp.TOTP((await client.post("/api/auth/mfa/enrol")).json()["secret"])
        assert (await client.post("/api/auth/mfa/confirm", json={"code": totp.now()})).status_code == 200
    await _set_policy("everyone")
    now = datetime.now(UTC)
    locked_until = now + timedelta(hours=1)
    # The account's second step locked from every address, and the address the codes came from locked on its own.
    held = {_EVERY_ADDRESS: _SECOND_STEP_ACCOUNT_BUDGET, "198.51.100.7": 5}
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        for ip, count in held.items():
            db.add(LoginAttempt(identifier=VIEWER, ip=ip, failure_count=count, last_failure_at=now, locked_until=locked_until))
        await db.commit()

    async with _client(client=("192.0.2.10", 50000)) as elsewhere:
        challenge = (await elsewhere.post("/api/auth/login", json={"email": VIEWER, "password": PASSWORD})).json()["challenge"]
        code = await elsewhere.post("/api/auth/login/mfa", json={"challenge": challenge, "code": totp.now()})
        assert code.status_code == 429 and "locked for an hour" in code.json()["detail"], code.text
    async with _client(client=("127.0.0.1", 50000)) as client:
        assert (await _passkey_sign_in(client, key)).status_code == 200
        assert (await client.get("/api/devices?pageSize=1")).status_code == 200
        # The recent factor a change of factors asks for under the policy: this sign-in's.
        assert (await client.post(f"{MINE}/options", json={"currentPassword": PASSWORD})).status_code == 200
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        rows = (await db.execute(select(LoginAttempt).where(LoginAttempt.identifier == VIEWER))).scalars().all()
        left = {row.ip: (row.failure_count, row.locked_until is not None) for row in rows}
    # The refused code above counted on the account's row; nothing a passkey did took a count away.
    assert left[_EVERY_ADDRESS][0] >= _SECOND_STEP_ACCOUNT_BUDGET and left[_EVERY_ADDRESS][1]
    assert left["198.51.100.7"] == (5, True) and "127.0.0.1" not in left


async def test_an_administrators_password_reset_removes_every_passkey_and_audits_how_many(people, audited):
    """Ruled 2026-12-09: a passkey signs in by itself, so a reset after a break-in has to take away one the intruder
    added. Every passkey of the account goes with its sessions and tokens; the owner signs in with the new password
    and adds theirs again."""
    key, _ = await _enrolled(VIEWER)
    other, _ = await _enrolled(VIEWER, existing=key)
    async with _client() as admin:
        await _sign_in(admin, ADMIN)
        assert {r["email"]: r["passkeys"] for r in (await admin.get("/api/accounts")).json()}[VIEWER] == 2
        reset = await admin.post(f"/api/accounts/{people[VIEWER]}/reset-password", json={"newPassword": PASSWORD})
        assert reset.status_code == 204, reset.text
        assert {r["email"]: r["passkeys"] for r in (await admin.get("/api/accounts")).json()}[VIEWER] == 0
    async with _client() as client:
        for removed in (key, other):
            refused = await _passkey_sign_in(client, removed)
            assert (refused.status_code, refused.json()["detail"]) == (401, passkeys.NOT_ACCEPTED)
        assert (await _sign_in(client, VIEWER)).status_code == 200
        assert (await client.get(MINE)).json() == []
        # Added again by its owner, a passkey signs in as before.
        assert (await _add(client, key)).status_code == 201
    async with _client() as client:
        assert (await _passkey_sign_in(client, key)).status_code == 200
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        # Sessions the removed passkeys signed in let go of them before their rows went.
        rows = await db.execute(select(AuthIdentity.id).where(AuthIdentity.account_id == people[VIEWER]))
        assert len(rows.scalars().all()) == 2  # the password and the one added again
    trail = [(r["actor_label"], r["metadata"]) for r in audited if r["action"] == "auth.passkey.removed"]
    assert trail == [(ADMIN, {"email": VIEWER, "removed": 2, "by_administrator": True, "reason": "password_reset"})]


async def test_a_passkey_sign_in_waiting_on_a_reset_finds_its_passkey_gone(people, monkeypatch):
    """The reset removes the passkeys under the account row's lock, and a passkey sign-in takes that lock before it
    reads the key: one that arrives while the reset is being written waits, then finds nothing to verify."""
    from sqlalchemy import text

    key, _ = await _enrolled(VIEWER)
    reached, release = asyncio.Event(), asyncio.Event()
    remove = passkeys.remove

    async def held(db, identities, **kwargs):
        await remove(db, identities, **kwargs)
        reached.set()
        await release.wait()

    monkeypatch.setattr(passkeys, "remove", held)
    async with _client() as admin, _client() as client:
        await _sign_in(admin, ADMIN)
        resetting = asyncio.create_task(
            admin.post(f"/api/accounts/{people[VIEWER]}/reset-password", json={"newPassword": PASSWORD})
        )
        await asyncio.wait_for(reached.wait(), 10)
        signing_in = asyncio.create_task(_passkey_sign_in(client, key))
        waiting = text("SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock' AND datname = current_database()")
        for _ in range(500):
            async with session_for_tenant(OPERATIONAL_TENANT_ID) as observer:
                if await observer.scalar(waiting):
                    break
            await asyncio.sleep(0.01)
        else:
            pytest.fail("the passkey sign-in never waited on the account row the reset holds")
        assert not signing_in.done()
        release.set()
        assert (await resetting).status_code == 204
        refused = await signing_in
        assert (refused.status_code, refused.json()["detail"]) == (401, passkeys.NOT_ACCEPTED)
    assert [row.auth_method for row in await _sessions(people[VIEWER]) if row.revoked_at is None] == []
