"""Enrolling a second factor (#653): status, a fresh secret, the code that proves it, new recovery codes.

The sign-in half — the challenge the password step returns and the route that redeems
it — lives in `app.api.auth` beside the lockout it shares. Everything here needs a
signed-in browser session, never a bearer token: a leaked token must not be able to
enrol a factor its owner does not hold.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import (
    _EVERY_ADDRESS,
    _SECOND_STEP_ACCOUNT_BUDGET,
    _SECOND_STEP_LOCKED,
    _clear_failures,
    _clear_second_step,
    _client_ip,
    _count_answer,
    _get_attempt,
    _lock_second_step,
    _record_failure,
)
from app.core import mfa
from app.core.audit import AuditAction, audit
from app.core.auth import Principal, as_utc, authorize_factor_change, current_principal, lock_active_session
from app.core.database import get_db, session_for_tenant
from app.core.tenancy import IDENTITY_RESOLUTION_TENANT_ID
from app.models.schema import AuthIdentity
from app.schemas.mfa import MfaCodeRequest, MfaConfirmOut, MfaEnrolOut, MfaStatusOut

router = APIRouter(prefix="/api/auth/mfa", tags=["auth"])
logger = logging.getLogger(__name__)


def _session_only(principal: Principal) -> None:
    if principal.auth_method != "session":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Two-factor enrolment requires a signed-in browser session"
        )


@router.get("", response_model=MfaStatusOut)
async def mfa_status(principal: Principal = Depends(current_principal)) -> MfaStatusOut:
    identity = mfa.identity_for(principal.account)
    return MfaStatusOut(
        enrolled=identity is not None and identity.confirmed_at is not None,
        pending=identity is not None and identity.confirmed_at is None,
        confirmed_at=identity.confirmed_at if identity else None,
        recovery_codes_remaining=len(identity.recovery_codes or []) if identity and identity.confirmed_at else 0,
    )


@router.post("/enrol", response_model=MfaEnrolOut)
async def enrol(principal: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)) -> MfaEnrolOut:
    """A fresh secret, shown once. Replaces an unconfirmed enrolment; a confirmed one has to
    be removed first, so a session that was hijacked cannot quietly swap the factor."""
    _session_only(principal)
    await authorize_factor_change(db, principal)
    account = principal.account
    identity = mfa.identity_for(account)
    if identity is not None and identity.confirmed_at is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A second factor is already enrolled on this account. Remove it before enrolling another.",
        )
    secret = mfa.mint_secret()
    if identity is None:
        identity = AuthIdentity(account_id=account.id, provider=mfa.PROVIDER, subject=account.id)
        db.add(identity)
    identity.secret_encrypted = secret
    identity.recovery_codes = []
    identity.last_otp_step = None
    await db.commit()
    logger.info("second factor enrolment started", extra={"account_id": account.id})
    return MfaEnrolOut(secret=secret, otpauth_url=mfa.otpauth_url(secret, account.email))


@router.post("/confirm", response_model=MfaConfirmOut)
async def confirm(
    payload: MfaCodeRequest, principal: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)
) -> MfaConfirmOut:
    """One valid code proves the phone holds the secret; from then on the password alone
    no longer signs this account in. Answers with the recovery codes, once."""
    _session_only(principal)
    await authorize_factor_change(db, principal)
    account = principal.account
    identity = mfa.identity_for(account)
    if identity is None or identity.confirmed_at is not None or not identity.secret_encrypted:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="There is no enrolment waiting for a code. Start one first."
        )
    now = datetime.now(UTC)
    step = mfa.verify_code(identity.secret_encrypted, payload.code, None, now=now)
    if step is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="That code was not accepted. Scan the QR code again, check the phone's clock, and type the current code.",
        )
    codes, hashes = mfa.mint_recovery_codes()
    identity.confirmed_at = now
    identity.last_otp_step = step
    identity.recovery_codes = hashes
    identity.last_used_at = now
    # This session proved possession just now; say so, the way a code-verified sign-in does.
    if principal.session is not None:
        principal.session.auth_method = mfa.METHOD_TOTP
    await db.commit()
    audit(AuditAction.MFA_ENROLLED, target_type="account", target_id=account.id, email=account.email)
    logger.info("second factor enrolled", extra={"account_id": account.id})
    return MfaConfirmOut(recovery_codes=codes, confirmed_at=now)


@router.post("/recovery-codes", response_model=MfaConfirmOut)
async def regenerate_recovery_codes(
    payload: MfaCodeRequest,
    request: Request,
    principal: Principal = Depends(current_principal),
    db: AsyncSession = Depends(get_db),
) -> MfaConfirmOut:
    """Ten new recovery codes in place of every old one, for a fresh code from the phone, so a
    session left open cannot mint itself a way back in. Wrong codes count as the sign-in second
    step's do, per address and per account from every address together, so a session sending
    its guesses from many addresses meets the same limit a sign-in does, and while the account's
    second step is locked this is refused too."""
    _session_only(principal)
    account = principal.account
    no_factor = HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This account has no second factor. Set one up first.")
    if mfa.confirmed(account) is None:
        raise no_factor
    ip, now = _client_ip(request), datetime.now(UTC)
    account_locked = HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=_SECOND_STEP_LOCKED)
    # Finish the browser read before opening the counts session. A commit returns the connection
    # while keeping the identity attached for the eventual write. _count_answer commits its own
    # transaction before the write below, and only then do the counts need a connection again.
    await db.commit()
    # The counts are the sign-in step's own rows, in the tenant every sign-in is resolved in,
    # whichever tenant this session has switched to: one budget for the account, not one per tenant.
    async with session_for_tenant(IDENTITY_RESOLUTION_TENANT_ID) as counts:
        attempt = await _get_attempt(counts, account.email, ip)
        if attempt is not None and attempt.locked_until is not None and as_utc(attempt.locked_until) > now:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Too many failed attempts. Try again later."
            )
        budget = await _get_attempt(counts, account.email, _EVERY_ADDRESS)
        if budget is not None and budget.locked_until is not None and as_utc(budget.locked_until) > now:
            raise account_locked
        # Counted before the code is checked, so answers sent at once each get their own number;
        # a right code clears the counts below, as a sign-in does.
        refused = await _count_answer(counts, account.email, _EVERY_ADDRESS, now)
        if refused > _SECOND_STEP_ACCOUNT_BUDGET:
            # Sent together with the answer that used the budget up: not checked.
            await _lock_second_step(counts, account, ip, now, at="recovery codes")
            raise account_locked
        # As the sign-in step does it: on the factor as reread under the account row's lock, which is
        # taken at home whichever tenant this session acts for. A session ended meanwhile is a 401.
        account, _ = await lock_active_session(db, principal)
        identity = mfa.confirmed(account)
        if identity is None:
            raise no_factor
        step = mfa.verify_code(identity.secret_encrypted or "", payload.code, identity.last_otp_step, now=now)
        if step is None:
            # Ends the lock, and hands the connection back before the refusal is counted on the other session.
            await db.commit()
            await _record_failure(counts, account.email, ip)
            if refused >= _SECOND_STEP_ACCOUNT_BUDGET:
                await _lock_second_step(counts, account, ip, now, at="recovery codes")
            audit(AuditAction.MFA_CHALLENGE_FAILED, outcome="failure", target_type="account", target_id=account.id)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="That code was not accepted: the current six digits from the authenticator app, each good once.",
            )
        codes, hashes = mfa.mint_recovery_codes()
        identity.last_otp_step = step
        identity.recovery_codes = hashes
        await db.commit()
        await _clear_failures(counts, account.email, ip)
        await _clear_second_step(counts, account.email)
        await counts.commit()
    audit(AuditAction.MFA_RECOVERY_CODES_REGENERATED, target_type="account", target_id=account.id, email=account.email)
    logger.info("recovery codes regenerated", extra={"account_id": account.id})
    return MfaConfirmOut(recovery_codes=codes, confirmed_at=identity.confirmed_at)
