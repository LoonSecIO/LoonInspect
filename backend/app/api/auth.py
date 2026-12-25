"""Sign-in, sign-out, the first-run setup, the tenant switch and the caller's own account.

The password step and the second step (#653) share one lockout per address and client. The
second step also counts refused codes per account, from every address together, and per
challenge (docs/auth-design.md §4.6). A passkey's sign-in (#955) is app.api.passkeys, which uses
the helpers here and neither counts toward, waits on nor clears any of them: a signature over a
fresh challenge is not a guess, and clearing the second step's count would hand whoever is
guessing codes a fresh budget each time the owner signs in.
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy import case, delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import mfa
from app.core.audit import AuditAction, audit, audit_repeated
from app.core.auth import (
    SESSION_COOKIE,
    Principal,
    account_for_session,
    as_utc,
    authorize_factor_change,
    clear_session_cookies,
    create_session,
    current_principal,
    lock_active_session,
    membership_roles,
    memberships_for,
    next_credential_generation,
    resolve_session,
    revoke_session,
    set_session_cookies,
)
from app.core.bootstrap import account_count, consume_claim_token, create_account, get_claim_token
from app.core.context import Actor
from app.core.database import get_db, rebind_tenant
from app.core.permissions import Permission, permissions_for
from app.core.security import hash_password, tokens_equal, verify_password
from app.core.sharing import record_setup_choice
from app.core.tenancy import IDENTITY_RESOLUTION_TENANT_ID
from app.core.version import get_app_version
from app.models.schema import Account, ApiToken, LoginAttempt, Tenant, UserSession
from app.schemas.accounts import PasswordChangeRequest
from app.schemas.auth import (
    AccountOut,
    AuthStatusOut,
    LoginRequest,
    MembershipOut,
    Role,
    SetupRequest,
    SwitchTenantRequest,
    TenantRef,
)
from app.schemas.mfa import MfaChallengeOut, MfaLoginRequest

router = APIRouter(prefix="/api/auth", tags=["auth"])
logger = logging.getLogger(__name__)

_LOCKOUT_THRESHOLD = 5
_LOCKOUT_BASE_SECONDS = 60
_LOCKOUT_MAX_SECONDS = 3600
# Bounds the exponent so a long-running attack can't ask Python to compute 2**900.
_LOCKOUT_MAX_EXPONENT = 16
_EMAIL_IDENTIFIER = TypeAdapter(EmailStr)

# The second step's own budgets, beside the lockout above. That lockout counts what one address
# does, so a caller with many addresses (or one whose X-Forwarded-For is believed, and so names
# its own) was never counted at all, and whoever holds the password mints a fresh challenge
# whenever one runs out: three codes in a million are right at any moment, and that is the only
# thing between a known password and a session. So a refused answer is also counted against the
# account, whoever sends it: the tenth within an hour of the one before locks the account's
# second step for an hour, from every address. And one challenge takes five answers; after that
# it is spent, and the password step is asked again.
_SECOND_STEP_ACCOUNT_BUDGET = 10
_SECOND_STEP_LOCK_SECONDS = 3600
_SECOND_STEP_CHALLENGE_BUDGET = 5
# The `ip` these budgets' `login_attempts` rows carry, on the account's identifier like the rest.
# A comma never appears in a client address: a socket peer is an IP address, and uvicorn splits
# X-Forwarded-For on commas. So no caller can name its way onto one of these rows.
_SECOND_STEP_ROWS = "second step, "
_EVERY_ADDRESS = _SECOND_STEP_ROWS + "every address"
_ONE_CHALLENGE = _SECOND_STEP_ROWS + "challenge "
# What a locked second step answers, at sign-in and wherever else a code is asked for
# (api/mfa.py's new recovery codes): one sentence, so a script and §44 of troubleshooting.md
# read the same words from both.
_SECOND_STEP_LOCKED = (
    "Too many failed attempts for this account. Its second step is locked for an hour, from every address;"
    " if you did not enter those codes, ask an administrator to reset your password."
)


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _account_out(
    account: Account,
    permissions: Iterable[Permission] | None = None,
    *,
    roles: list[str] | None = None,
    acting: uuid.UUID | None = None,
    memberships: list[tuple[Tenant, list[str]]] | None = None,
    mfa_enrolment_required: bool = False,
) -> AccountOut:
    roles = roles if roles is not None else sorted({row.role for row in account.roles})
    effective = permissions if permissions is not None else permissions_for(roles)
    acting = acting or account.tenant_id
    tenants = [
        MembershipOut(id=tenant.id, slug=tenant.slug, name=tenant.name, roles=tenant_roles, current=tenant.id == acting)
        for tenant, tenant_roles in (memberships or [])
    ]
    current = next((TenantRef(id=t.id, slug=t.slug, name=t.name) for t in tenants if t.current), None)
    return AccountOut(
        id=account.id,
        email=account.email,
        display_name=account.display_name,
        roles=roles,
        permissions=sorted(permission.value for permission in effective),
        is_break_glass=account.is_break_glass,
        tenant=current,
        tenants=tenants,
        mfa_enrolment_required=mfa_enrolment_required,
    )


def _canonical_identifier(identifier: str) -> str:
    """The EmailStr spelling setup and account creation store, or the identifier itself."""
    try:
        return _EMAIL_IDENTIFIER.validate_python(identifier).lower()
    except ValidationError:
        # Environment bootstrap accepts private domains and other stored identifiers.
        return identifier


async def _account_for_login(db: AsyncSession, identifier: str) -> Account | None:
    """Resolve one stored identifier before checking credentials."""
    candidates = [identifier]
    canonical = _canonical_identifier(identifier)
    if canonical != identifier:
        candidates.append(canonical)
    accounts = {account.email: account for account in await db.scalars(select(Account).where(Account.email.in_(candidates)))}
    # Exact storage wins, including a raw environment identifier. Only its absence
    # permits the EmailStr normalization used by setup and account creation; a wrong
    # password, disabled account or MFA requirement must never try a second account.
    return next((accounts[email] for email in candidates if email in accounts), None)


async def _get_attempt(db: AsyncSession, identifier: str, ip: str) -> LoginAttempt | None:
    # The row is keyed on the canonical spelling, worked out from the identifier alone.
    # Keying a matched account on its stored spelling and a miss on the entered one would
    # let a second spelling of an address (a display name, a decomposed accent) answer
    # 429 for an address that exists and 401 for one that does not: an enumeration
    # oracle. The second-factor steps pass the stored spelling and reach the same row.
    key = _canonical_identifier(identifier)
    result = await db.execute(select(LoginAttempt).where(LoginAttempt.identifier == key, LoginAttempt.ip == ip))
    return result.scalar_one_or_none()


async def _record_failure(db: AsyncSession, identifier: str, ip: str) -> None:
    now = datetime.now(UTC)
    attempt = await _get_attempt(db, identifier, ip)

    if attempt is None:
        # Two first failures for one (identifier, ip) — the same wrong password from the
        # same address, twice at once — both find no row above, and the second INSERT
        # used to raise IntegrityError against uq_login_attempt_identifier_ip: a 500 on
        # the login path (#134). ON CONFLICT DO NOTHING lets the loser adopt the winner's
        # row instead of failing on it. A lost increment is acceptable here; a 500 is
        # not. The tenant is the column's own default, as on every ORM insert.
        await db.execute(
            pg_insert(LoginAttempt)
            .values(identifier=_canonical_identifier(identifier), ip=ip, failure_count=0, last_failure_at=now)
            .on_conflict_do_nothing(constraint="uq_login_attempt_identifier_ip")
        )
        attempt = await _get_attempt(db, identifier, ip)
    if attempt is not None:
        # Under the row's lock: an UPDATE of a row a sign-in has just cleared would be a 500.
        locked = select(LoginAttempt).where(LoginAttempt.id == attempt.id).with_for_update()
        attempt = (await db.execute(locked.execution_options(populate_existing=True))).scalar_one_or_none()
    if attempt is None:
        # The row was cleared by a successful login in between. Nothing to count against: the
        # address just signed in.
        await db.commit()
        return

    attempt.failure_count += 1
    attempt.last_failure_at = now

    if attempt.failure_count >= _LOCKOUT_THRESHOLD:
        exponent = min(attempt.failure_count - _LOCKOUT_THRESHOLD, _LOCKOUT_MAX_EXPONENT)
        backoff = min(_LOCKOUT_BASE_SECONDS * (2**exponent), _LOCKOUT_MAX_SECONDS)
        attempt.locked_until = now + timedelta(seconds=backoff)

    await db.commit()


async def _clear_failures(db: AsyncSession, identifier: str, ip: str) -> None:
    attempt = await _get_attempt(db, identifier, ip)
    if attempt is not None:
        await db.delete(attempt)


async def _count_answer(db: AsyncSession, identifier: str, row: str, now: datetime) -> int:
    """Count one second-step answer on a budget's row before the code is checked, and return
    the count, this answer's included.

    One statement and committed at once, so answers sent together each get their own number:
    read first and counted after, fifty answers at once would all be checked against the same
    old count. An hour since the last answer counted, or a lock that has run out, starts the
    count again. A right answer is not handed back: signing in clears the rows instead.
    """
    table = LoginAttempt.__table__
    counted = await db.execute(
        pg_insert(LoginAttempt)
        .values(identifier=_canonical_identifier(identifier), ip=row, failure_count=1, last_failure_at=now)
        .on_conflict_do_update(
            constraint="uq_login_attempt_identifier_ip",
            set_={
                "failure_count": case(
                    (
                        or_(
                            table.c.last_failure_at < now - timedelta(seconds=_SECOND_STEP_LOCK_SECONDS),
                            table.c.locked_until <= now,
                        ),
                        1,
                    ),
                    else_=table.c.failure_count + 1,
                ),
                "locked_until": case((table.c.locked_until <= now, None), else_=table.c.locked_until),
                "last_failure_at": now,
            },
        )
        .returning(table.c.failure_count)
    )
    await db.commit()
    return counted.scalar_one()


async def _count_challenge_answer(db: AsyncSession, identifier: str, challenge: str, now: datetime) -> int:
    """`_count_answer` for one challenge, on a digest of it (never the token). A challenge lives
    five minutes, so the account's rows for challenges not answered since are dropped first."""
    await db.execute(
        delete(LoginAttempt).where(
            LoginAttempt.identifier == _canonical_identifier(identifier),
            LoginAttempt.ip.startswith(_ONE_CHALLENGE),
            LoginAttempt.last_failure_at < now - timedelta(seconds=mfa.CHALLENGE_TTL_SECONDS),
        )
    )
    return await _count_answer(db, identifier, _ONE_CHALLENGE + hashlib.sha256(challenge.encode()).hexdigest()[:32], now)


async def _lock_second_step(db: AsyncSession, account: Account, ip: str, now: datetime, *, at: str = "sign-in") -> None:
    """Lock the account's second step for an hour, from every address, and say so once: answers
    past the budget together find it locked already and add nothing to the log or the trail.
    `at` is the step whose answer used the budget up, for the log line: `sign-in`, or
    `recovery codes` when a signed-in session asked for new ones (api/mfa.py)."""
    key = _canonical_identifier(account.email)
    until = now + timedelta(seconds=_SECOND_STEP_LOCK_SECONDS)
    refused = (
        await db.execute(
            update(LoginAttempt)
            .where(
                LoginAttempt.identifier == key,
                LoginAttempt.ip == _EVERY_ADDRESS,
                or_(LoginAttempt.locked_until.is_(None), LoginAttempt.locked_until <= now),
            )
            .values(locked_until=until)
            .returning(LoginAttempt.failure_count)
            .execution_options(synchronize_session=False)
        )
    ).scalar_one_or_none()
    # Where the refusals came from, as the address lockout saw them: one address is likely the
    # owner (or everyone, if the app sees a proxy's address for every caller); many is not.
    addresses = await db.scalar(
        select(func.count())
        .select_from(LoginAttempt)
        .where(
            LoginAttempt.identifier == key,
            LoginAttempt.ip.not_like(_SECOND_STEP_ROWS + "%"),
            LoginAttempt.last_failure_at >= now - timedelta(seconds=_SECOND_STEP_LOCK_SECONDS),
        )
    )
    await db.commit()
    if refused is None:
        return
    logger.warning(
        "second step locked for an hour: this account's codes were refused too often, from every address"
        " together. If its owner did not send them, someone else holds its password, or one of its signed-in"
        " sessions when `at` is recovery codes: another administrator resets it on Settings › Accounts, which ends"
        " the lock and its sessions as well. Left alone, the lock ends on its own",
        extra={
            "at": at,
            "account_id": account.id,
            "email": account.email,
            "refused": refused,
            "addresses": addresses,
            "client_ip": ip,
            "locked_until": until.isoformat(),
        },
    )
    audit(
        AuditAction.MFA_LOCKED,
        outcome="failure",
        # In the account's own tenant trail, where its administrators read. The refused codes
        # before it went to the system trail: nobody had signed in to name a tenant.
        actor=Actor(type="anonymous", tenant_id=account.tenant_id),
        target_type="account",
        target_id=account.id,
        email=account.email,
        refused=refused,
        addresses=addresses,
        locked_until=until.isoformat(),
    )


async def _clear_second_step(db: AsyncSession, identifier: str) -> None:
    """Drop the account's second-step rows: its count from every address, the lock that count
    set, and its challenges' counts. The address lockout's rows stay. The caller commits.

    A sign-in through the second step does this, and so does a right code for new recovery codes
    (api/mfa.py), which proves the same factor from a signed-in session; and so do the two acts by
    which another administrator ends what was being counted (api/accounts.py): a password reset
    and removing the factor. Disabling the account does not, since its password and factor come back as they
    were. Nor does the owner's own password change: it takes a session and the current password,
    and whoever holds both would get ten more answers with each change.
    """
    await db.execute(
        delete(LoginAttempt).where(
            LoginAttempt.identifier == _canonical_identifier(identifier), LoginAttempt.ip.startswith(_SECOND_STEP_ROWS)
        )
    )


@router.get("/status", response_model=AuthStatusOut)
async def auth_status(request: Request, db: AsyncSession = Depends(get_db)) -> AuthStatusOut:
    """Unauthenticated probe the SPA calls on load, to decide between the first-run
    wizard, the login screen, and the app itself."""
    total = await account_count(db)

    authenticated = False
    raw_token = request.cookies.get(SESSION_COOKIE)
    if raw_token:
        # A live session is not enough: the account behind it must still be allowed to
        # use it, or a disabled user's un-revoked cookie reads as signed in here while
        # every real route rejects and revokes it. Same predicate the real path uses.
        session = await resolve_session(db, raw_token)
        authenticated = session is not None and await account_for_session(db, session) is not None

    # Anyone who can reach the port can call this, so the build only rides along for a
    # caller who has signed in — or on an unclaimed instance, which is already offering
    # that caller the first admin account. See GET /api/system/version for the
    # authenticated read, and the image's OCI labels for a host that can't sign in.
    setup_required = total == 0
    version = get_app_version() if (authenticated or setup_required) else None

    return AuthStatusOut(setup_required=setup_required, authenticated=authenticated, version=version)


@router.post("/setup", response_model=AccountOut, status_code=status.HTTP_201_CREATED)
async def setup(
    payload: SetupRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> AccountOut:
    """Create the first administrator. Only reachable while zero accounts exist, and
    only with the claim token printed to the container logs at startup."""
    if await account_count(db) > 0:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Setup has already been completed")

    expected = get_claim_token()
    if expected is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Setup is not available")

    if not tokens_equal(payload.claim_token.strip(), expected):
        logger.warning("setup claim rejected", extra={"client_ip": _client_ip(request)})
        audit(AuditAction.SETUP_REJECTED, outcome="failure", reason="invalid_claim_token")
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid claim token")

    account, identity = await create_account(
        db,
        email=payload.email,
        display_name=payload.display_name,
        password=payload.password,
        roles=[Role.admin.value],
    )

    session, raw_token = await create_session(
        db,
        account,
        identity_id=identity.id,
        ip=_client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )
    account.last_login_at = datetime.now(UTC)
    await db.commit()

    # `account` was constructed in Python rather than loaded by a query, so its roles
    # relationship has never been populated. Reading it would trigger a lazy load,
    # which under asyncio raises MissingGreenlet instead of quietly issuing a query.
    await db.refresh(account, ["roles"])

    # The wizard's sharing answer, written down before the operator is handed the app.
    # Both answers, not just "no": an install only shares because someone said so here,
    # so a yes that is never written is a yes that never happened.
    await record_setup_choice(db, share=payload.share_community_data)

    consume_claim_token()
    set_session_cookies(response, raw_token, session.csrf_token)

    logger.info(
        "first administrator created",
        extra={"account_id": account.id, "email": account.email, "client_ip": _client_ip(request)},
    )
    audit(
        AuditAction.SETUP_COMPLETED,
        actor=Actor(type="account", id=account.id, label=account.email, tenant_id=account.tenant_id),
        target_type="account",
        target_id=account.id,
        role=Role.admin.value,
        # On the same event rather than a second SHARING_SETTINGS_UPDATED row: this is
        # the answer to a question asked once, at setup, and an auditor reconstructing
        # "did anyone consent, and when" should find it where the consent was given.
        community_sharing=payload.share_community_data,
    )
    return _account_out(account)


@router.post(
    "/login",
    response_model=AccountOut,
    responses={202: {"model": MfaChallengeOut, "description": "The password was accepted and a second factor is required."}},
)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> AccountOut:
    email = payload.email.strip().lower()
    account = await _account_for_login(db, email)
    # The generation the session is minted under, taken now, from the account row, which is
    # read before its identities and so before the password hash: a password change or
    # reset that commits after this line, while the password is being checked, has moved
    # the account past it, and this sign-in's session is refused on first use. (Read the
    # other way round, the session could carry the new generation and the old password.)
    generation = account.credential_generation if account is not None else 0
    # Logged and audited as the lockout row's key, whether or not an account matched.
    email = _canonical_identifier(email)
    ip = _client_ip(request)
    now = datetime.now(UTC)

    attempt = await _get_attempt(db, email, ip)
    locked_until = as_utc(attempt.locked_until) if attempt is not None else None
    if locked_until is not None and locked_until > now:
        # Refused before any password is read, so one can follow another at once until the lock ends: the first is
        # written and logged, and the rest are counted into one record when the lock ends (app.core.audit).
        if audit_repeated(
            AuditAction.LOGIN_BLOCKED,
            key=(email, ip, locked_until),
            until=locked_until,
            outcome="failure",
            attempted_email=email,
            failure_count=attempt.failure_count if attempt else None,
        ):
            logger.warning(
                "login blocked by lockout",
                extra={"email": email, "client_ip": ip, "failure_count": attempt.failure_count},
            )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed attempts. Try again later.",
        )

    identity = None
    if account is not None:
        identity = next((row for row in account.identities if row.provider == "local"), None)

    # Runs unconditionally, including when no account matched — verify_password falls
    # back to a dummy hash so an unknown address costs the same time as a real one.
    password_ok = verify_password(identity.secret_hash if identity else None, payload.password)

    if account is None or identity is None or not password_ok or account.status != "active" or account.is_service_account:
        await _record_failure(db, email, ip)
        # One message for every failure mode above. Distinguishing "no such account"
        # from "wrong password" from "disabled" hands an attacker a free account
        # enumeration oracle.
        logger.warning("login failed", extra={"email": email, "client_ip": ip})
        # The audit record deliberately does not say *why* it failed. The response
        # doesn't distinguish the cases, and a log an operator can read to learn that
        # an address exists would reintroduce the enumeration oracle by another route.
        audit(AuditAction.LOGIN_FAILED, outcome="failure", attempted_email=email)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")

    if mfa.confirmed(account) is not None:
        # An enrolled account gets a short-lived challenge here, never a session (#653). The
        # address's failures stand until the second step signs in: the code is the half still
        # unproven, so a password step between wrong codes must not wipe their count.
        logger.info("login needs a second factor", extra={"account_id": account.id, "client_ip": ip})
        challenge = MfaChallengeOut(challenge=mfa.challenge_token(account.id, generation), methods=["totp", "recovery"])
        return JSONResponse(status_code=status.HTTP_202_ACCEPTED, content=challenge.model_dump(by_alias=True))

    await _clear_failures(db, email, ip)
    roles = sorted({row.role for row in account.roles})
    # A password session: a passkey the account holds answers the policy only when it signs a session in (#955).
    enrolment_required = await mfa.enrolment_required(db, account, roles, account.tenant_id, "password")
    if account.is_break_glass and await mfa.policy_asks(db, roles, account.tenant_id):
        logger.info("break-glass sign-in without a second factor: the policy exempts it", extra={"account_id": account.id})

    session, raw_token = await create_session(
        db,
        account,
        identity_id=identity.id,
        ip=ip,
        user_agent=request.headers.get("user-agent"),
        credential_generation=generation,
    )
    account.last_login_at = now
    identity.last_used_at = now
    await db.commit()

    set_session_cookies(response, raw_token, session.csrf_token)

    # Break-glass logins are logged at WARNING so the SSO-enforcement exemption can't
    # be used quietly — this is the line a SIEM rule should alert on.
    emit = logger.warning if account.is_break_glass else logger.info
    emit(
        "login succeeded",
        extra={
            "account_id": account.id,
            "email": account.email,
            "client_ip": ip,
            "break_glass": account.is_break_glass,
        },
    )
    audit(
        AuditAction.LOGIN_SUCCEEDED,
        # Explicit actor: the global dependency skips public paths, so nothing has
        # populated the request context by the time a login is being recorded.
        actor=Actor(type="account", id=account.id, label=account.email, tenant_id=account.tenant_id),
        target_type="account",
        target_id=account.id,
        auth_method="password",
        break_glass=account.is_break_glass,
        roles=roles,
    )
    return _account_out(account, memberships=await memberships_for(db, account), mfa_enrolment_required=enrolment_required)


@router.post("/login/mfa", response_model=AccountOut)
async def login_mfa(
    payload: MfaLoginRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> AccountOut:
    """The second sign-in step (#653): the challenge from the password step plus a code or a
    recovery code. Failures share the password lockout, and count against the account and the
    challenge besides (the budgets at the top of this module)."""
    ip = _client_ip(request)
    now = datetime.now(UTC)
    expired = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="The sign-in challenge has expired or is not valid. Start again from the password step.",
    )
    account_locked = HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=_SECOND_STEP_LOCKED)
    challenge = mfa.read_challenge(payload.challenge, now=now)
    account_id, generation = challenge if challenge is not None else (None, None)
    account = await db.get(Account, account_id) if account_id else None
    identity = mfa.confirmed(account) if account is not None and account.status == "active" else None
    if account is None or identity is None:
        raise expired
    if generation != account.credential_generation:
        # The password step passed before the account's password was changed or reset, or
        # the account disabled: that ended what the old password started, this challenge
        # included. The session below carries the challenge's generation as well, for a
        # containment that commits between this check and its row.
        logger.info(
            "sign-in challenge refused: the account's password was changed or reset, or the account disabled, "
            "after its password step; the next sign-in starts from the password",
            extra={"account_id": account.id, "client_ip": ip},
        )
        raise expired

    attempt = await _get_attempt(db, account.email, ip)
    locked_until = as_utc(attempt.locked_until) if attempt is not None else None
    if locked_until is not None and locked_until > now:
        audit(AuditAction.LOGIN_BLOCKED, outcome="failure", attempted_email=account.email, failure_count=attempt.failure_count)
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Too many failed attempts. Try again later.")

    budget = await _get_attempt(db, account.email, _EVERY_ADDRESS)
    budget_locked_until = as_utc(budget.locked_until) if budget is not None else None
    if budget_locked_until is not None and budget_locked_until > now:
        audit(
            AuditAction.LOGIN_BLOCKED,
            outcome="failure",
            attempted_email=account.email,
            failure_count=budget.failure_count,
            lockout="account",
        )
        raise account_locked

    # Counted before the code is checked (see _count_answer), so the budget holds however many
    # answers arrive at once; a right one clears the counts below.
    refused = await _count_answer(db, account.email, _EVERY_ADDRESS, now)
    if refused > _SECOND_STEP_ACCOUNT_BUDGET:
        # Sent together with the answer that used the budget up: none of these is checked.
        await _lock_second_step(db, account, ip, now)
        raise account_locked
    if await _count_challenge_answer(db, account.email, payload.challenge, now) > _SECOND_STEP_CHALLENGE_BUDGET:
        # Not checked either, but a refused answer all the same: it counts toward the account.
        if refused >= _SECOND_STEP_ACCOUNT_BUDGET:
            await _lock_second_step(db, account, ip, now)
        audit(
            AuditAction.MFA_CHALLENGE_FAILED,
            outcome="failure",
            target_type="account",
            target_id=account.id,
            reason="challenge_spent",
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=(
                f"This sign-in has had {_SECOND_STEP_CHALLENGE_BUDGET} wrong codes, the most one challenge takes."
                " Start again from the password step."
            ),
        )

    # Checked and spent on the factor as reread under the account row's lock, and committed before
    # anything else is done with the code: of two answers with one code, the second meets what the
    # first wrote (docs/auth-design.md §4.6). The lock ends with that commit, so the lockout rows
    # below are cleared without it, the order a reset relies on (api/accounts.py).
    account = await db.get(Account, account_id, with_for_update=True, populate_existing=True)
    identity = mfa.confirmed(account) if account is not None and account.status == "active" else None
    if account is None or identity is None or generation != account.credential_generation:
        logger.info(
            "sign-in challenge refused: the account's password was changed or reset, its second factor removed, or "
            "the account disabled, while its code was being answered; the audit log says which, and the next sign-in "
            "starts from the password",
            extra={"account_id": account_id, "client_ip": ip},
        )
        raise expired
    method = None
    step = mfa.verify_code(identity.secret_encrypted or "", payload.code, identity.last_otp_step, now=now)
    if step is not None:
        method, identity.last_otp_step = mfa.METHOD_TOTP, step
    elif mfa.consume_recovery_code(identity, payload.code):
        method = mfa.METHOD_RECOVERY
    await db.commit()

    if method == mfa.METHOD_RECOVERY:
        audit(
            AuditAction.MFA_RECOVERY_CODE_USED,
            actor=Actor(type="account", id=account.id, label=account.email, tenant_id=account.tenant_id),
            target_type="account",
            target_id=account.id,
            remaining=len(identity.recovery_codes),
        )
    elif method is None:
        await _record_failure(db, account.email, ip)
        if refused >= _SECOND_STEP_ACCOUNT_BUDGET:
            await _lock_second_step(db, account, ip, now)
        logger.warning("second factor refused", extra={"account_id": account.id, "client_ip": ip, "refused": refused})
        audit(AuditAction.MFA_CHALLENGE_FAILED, outcome="failure", target_type="account", target_id=account.id)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=(
                "That code was not accepted: six digits, a new one every 30 seconds, each good once; a recovery code works too."
            ),
        )

    await _clear_failures(db, account.email, ip)
    # The account's count and its challenges' rows go with a sign-in, as the address's does.
    await _clear_second_step(db, account.email)
    try:
        session, raw_token = await create_session(
            db,
            account,
            identity_id=identity.id,
            auth_method=method,
            factor_verified_at=now,
            ip=ip,
            user_agent=request.headers.get("user-agent"),
            credential_generation=generation,
        )
    except IntegrityError as exc:
        if getattr(getattr(exc.orig, "__cause__", None), "constraint_name", None) != "sessions_identity_id_fkey":
            raise
        # The factor this session would name went between the two commits: an administrator removed it.
        await db.rollback()
        logger.info(
            "sign-in challenge refused: the account's second factor was removed just after its code was accepted; "
            "auth.mfa.removed in the audit log says by whom, and the next sign-in starts from the password",
            extra={"account_id": account_id, "client_ip": ip},
        )
        raise expired from None
    account.last_login_at = now
    identity.last_used_at = now
    await db.commit()
    set_session_cookies(response, raw_token, session.csrf_token)
    emit = logger.warning if account.is_break_glass else logger.info
    emit("login succeeded", extra={"account_id": account.id, "email": account.email, "client_ip": ip, "auth_method": method})
    audit(
        AuditAction.LOGIN_SUCCEEDED,
        actor=Actor(type="account", id=account.id, label=account.email, tenant_id=account.tenant_id),
        target_type="account",
        target_id=account.id,
        auth_method=method,
        break_glass=account.is_break_glass,
        roles=sorted({row.role for row in account.roles}),
    )
    return _account_out(account, memberships=await memberships_for(db, account))


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(request: Request, db: AsyncSession = Depends(get_db)) -> Response:
    raw_token = request.cookies.get(SESSION_COOKIE)

    if raw_token:
        session = await resolve_session(db, raw_token)
        if session is not None:
            await revoke_session(db, session)
            await db.commit()
            logger.info("logout", extra={"account_id": session.account_id})

            # Fetched only for the label: logout is a public path, so nothing has
            # resolved the principal, and an audit line identifying the actor by UUID
            # alone is unreadable three weeks later.
            account = await db.get(Account, session.account_id)
            audit(
                AuditAction.LOGOUT,
                actor=Actor(
                    type="account",
                    id=session.account_id,
                    label=account.email if account else session.account_id,
                    # From the session rather than the account: the session is what is
                    # being ended, and it may outlive the account row being readable.
                    tenant_id=session.tenant_id,
                ),
                target_type="session",
                target_id=session.id,
            )

    # Cookies are cleared whether or not a session was found, so a stale cookie can
    # always be shed.
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    clear_session_cookies(response)
    return response


@router.post("/change-password", status_code=status.HTTP_204_NO_CONTENT)
async def change_password(
    payload: PasswordChangeRequest,
    request: Request,
    principal: Principal = Depends(current_principal),
    db: AsyncSession = Depends(get_db),
) -> None:
    # Session only. Allowing a bearer token to change its owner's password would let a
    # leaked token lock the actual owner out of their own account.
    if principal.auth_method != "session":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Password changes require a signed-in browser session",
        )

    # Count against the same address as sign-in even after switching organizations. Reuse
    # the request connection. The credential check below restores the home tenant for the write.
    account = principal.account

    def audit_failure(reason: str) -> None:
        audit(AuditAction.PASSWORD_CHANGED, outcome="failure", target_type="account", target_id=account.id, reason=reason)

    ip = _client_ip(request)
    await rebind_tenant(db, IDENTITY_RESOLUTION_TENANT_ID)
    attempt = await _get_attempt(db, account.email, ip)
    locked_until = as_utc(attempt.locked_until) if attempt else None
    if locked_until is not None and locked_until > datetime.now(UTC):
        audit_failure("locked")
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Too many failed attempts. Try again later.")

    identity = next((row for row in account.identities if row.provider == "local"), None)
    if identity is None or not verify_password(identity.secret_hash, payload.current_password):
        await _record_failure(db, account.email, ip)
        audit_failure("current_password_incorrect")
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Current password is incorrect")

    new_hash = hash_password(payload.new_password)
    # Keep the generation from the password check. The account and session are
    # refreshed under lock before the conditional write.
    checked_generation = principal.session.credential_generation
    try:
        await authorize_factor_change(db, principal)
    except HTTPException as exc:
        if exc.status_code == status.HTTP_403_FORBIDDEN:
            audit_failure("recent_factor_required")
            raise
        if exc.status_code != status.HTTP_401_UNAUTHORIZED:
            raise
        # The account was refreshed under lock. If it is unchanged, only the
        # session ended, for example when the user signed out in another tab.
        if account.status == "active" and account.credential_generation == checked_generation:
            audit_failure("session_ended")
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Your password was not changed because this session ended. Sign in again and retry the change.",
            ) from None
        generation = None
    else:
        generation = await next_credential_generation(db, account.id, expected=checked_generation)
    if generation is None:
        logger.warning(
            "password change refused: the account's password was reset or changed, or the account disabled, while "
            "this change was in flight; nothing was written, and the audit trail's password and account events "
            "around it say which",
            extra={"account_id": principal.account.id},
        )
        audit_failure("contained_in_flight")
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Your password was not changed: it was changed or reset elsewhere, or the account was disabled, "
                "while this change was being made. If you are signed out, sign in again with the current password; "
                "if you did not expect a change, ask an administrator who made it."
            ),
        )

    now = datetime.now(UTC)
    identity.secret_hash = new_hash
    identity.password_changed_at = now

    # Every other session dies; this one survives so the user isn't logged out by their
    # own password change, carried to the new generation with the account. Sessions still
    # being signed in with the old password carry the old one and end on first use.
    await db.execute(
        update(UserSession)
        .where(
            UserSession.account_id == principal.account.id,
            UserSession.id != (principal.session.id if principal.session else ""),
            UserSession.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )
    await db.execute(update(UserSession).where(UserSession.id == principal.session.id).values(credential_generation=generation))
    # API tokens are deliberately left alone — a routine rotation shouldn't silently break
    # the macOS client and every CI job. Revoking those is a separate, explicit action on
    # the API Tokens page. So the live ones move to the new generation too; a token still
    # being minted by a session this change ends does not, and is refused on first use.
    await db.execute(
        update(ApiToken)
        .where(
            ApiToken.account_id == principal.account.id,
            ApiToken.revoked_at.is_(None),
            ApiToken.credential_generation == generation - 1,
        )
        .values(credential_generation=generation)
    )
    await db.commit()

    audit(
        AuditAction.PASSWORD_CHANGED,
        target_type="account",
        target_id=principal.account.id,
        email=principal.account.email,
    )
    logger.info("password changed", extra={"account_id": principal.account.id})


@router.get("/me", response_model=AccountOut)
async def me(principal: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)) -> AccountOut:
    """The caller, the tenant they act for, and every tenant they may act for (#36)."""
    return _account_out(
        principal.account,
        principal.permissions,
        roles=sorted(await membership_roles(db, principal.account, principal.tenant_id) or []),
        acting=principal.tenant_id,
        memberships=await memberships_for(db, principal.account),
        mfa_enrolment_required=principal.mfa_enrolment_required,
    )


@router.post("/switch-tenant", response_model=AccountOut)
async def switch_tenant(
    payload: SwitchTenantRequest,
    request: Request,
    response: Response,
    principal: Principal = Depends(current_principal),
    db: AsyncSession = Depends(get_db),
) -> AccountOut:
    """Act for another tenant the account holds a membership in (#36, ruled 2026-09-10).

    An explicit act that produces a new session state, never a mutation of the current
    one: the session that made this request is revoked and a new one is minted for the
    target — the credential is what names the acting tenant (#35), so switching reissues
    it. A session credential only; a token acts for the tenant it was issued under for
    its whole life. Audited in both trails: the tenant left and the tenant entered.
    """
    if principal.session is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only a signed-in session can switch tenants")
    account, source = await lock_active_session(db, principal)
    target = payload.tenant_id
    roles = await membership_roles(db, account, target)
    if roles is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This account holds no membership in that tenant")
    left = principal.tenant_id

    # The session row and the account live at home; the new row goes there too, and
    # the index says which tenant it acts for.
    await revoke_session(db, source)
    session, raw_token = await create_session(
        db,
        account,
        identity_id=source.identity_id,
        auth_method=source.auth_method,
        factor_verified_at=source.factor_verified_at,
        ip=_client_ip(request),
        user_agent=request.headers.get("user-agent"),
        acting_tenant_id=target,
        # The replaced session's own, reread under the account lock (lock_active_session, which
        # refuses one the account has moved past): a disable or a password reset waits on that
        # lock, then revokes the new row and moves the account past it.
        credential_generation=source.credential_generation,
    )
    await db.commit()
    set_session_cookies(response, raw_token, session.csrf_token)

    for trail in (left, target):
        audit(
            AuditAction.TENANT_SWITCHED,
            actor=Actor(type="account", id=account.id, label=account.email, tenant_id=trail),
            target_type="tenant",
            target_id=str(target),
            from_tenant=str(left),
            to_tenant=str(target),
            roles=roles,
        )
    logger.info("tenant switched", extra={"account_id": account.id, "from_tenant": str(left), "to_tenant": str(target)})
    memberships = await memberships_for(db, account)
    owed = await mfa.enrolment_required(db, account, roles, target, session.auth_method)
    return _account_out(account, roles=roles, acting=target, memberships=memberships, mfa_enrolment_required=owed)
