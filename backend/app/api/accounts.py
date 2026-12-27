from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent import orders
from app.api.agent_orders import TARGET as ORDER_TARGET
from app.api.auth import _clear_second_step
from app.core import mfa, passkeys
from app.core.audit import AuditAction, audit
from app.core.auth import (
    Principal,
    current_principal,
    end_all_credentials,
    mark_sign_ins_ended,
    require,
    require_session,
    revoke_all_sessions,
)
from app.core.bootstrap import create_account
from app.core.context import NO_CLIENT, reset_client, set_client, system_actor_for
from app.core.database import get_db, session_for_tenant
from app.core.permissions import Permission, Role
from app.core.security import hash_password
from app.core.tenancy import IDENTITY_RESOLUTION_TENANT_ID
from app.models.schema import Account, AccountRole, AuthIdentity, UserSession
from app.schemas.accounts import (
    AccountCreateRequest,
    AccountSummaryOut,
    AccountUpdateRequest,
    PasswordResetRequest,
)

router = APIRouter(prefix="/api/accounts", tags=["accounts"])
logger = logging.getLogger(__name__)

_VALID_ROLES = {role.value for role in Role}
_VALID_STATUSES = {"active", "disabled"}

# Role grants this API owns. Rows from any other source belong to the system that
# created them — a future IdP group sync reconciles its own and must not have them
# deleted out from under it by a human edit here.
_MANUAL = "manual"

# Every write here answers a signed-in browser session only. An account created with a password the
# caller chose, a role granted, a password reset or a factor removed outlives the credential that did
# it, so an API token doing any of them would turn its own revocation into no containment at all: the
# rule token minting and password changes already follow (docs/auth-design.md §4.3).
SESSION_ONLY = (
    "Account changes require a signed-in browser session. An API token cannot create, change or "
    "reset accounts or remove a second factor or passkeys; sign in to LoonInspect in a browser and use "
    "Settings › Accounts."
)
_ACCOUNT_WRITE = [Depends(require(Permission.ACCOUNT_WRITE)), Depends(require_session(SESSION_ONLY))]


def _to_out(account: Account) -> AccountSummaryOut:
    return AccountSummaryOut(
        id=account.id,
        email=account.email,
        display_name=account.display_name,
        status=account.status,
        roles=sorted({row.role for row in account.roles}),
        is_break_glass=account.is_break_glass,
        is_service_account=account.is_service_account,
        external_source=account.external_source,
        created_at=account.created_at,
        last_login_at=account.last_login_at,
        mfa_enrolled=mfa.confirmed(account) is not None,
        passkeys=len(passkeys.passkeys_of(account)),
    )


async def _get_or_404(db: AsyncSession, account_id: str, *, lock: bool = False) -> Account:
    account = await db.get(Account, account_id, with_for_update=lock, populate_existing=lock)
    if account is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found")
    return account


def _validate_roles(roles: list[str]) -> list[str]:
    unknown = sorted(set(roles) - _VALID_ROLES)
    if unknown:
        raise HTTPException(status_code=422, detail=f"Unknown role(s): {', '.join(unknown)}")
    return sorted(set(roles))


async def _active_admin_ids(db: AsyncSession, exclude: str | None = None) -> set[str]:
    """Accounts that can still administer the system. The guard rails below are all
    expressed in terms of this set."""
    query = (
        select(Account.id)
        .join(AccountRole, AccountRole.account_id == Account.id)
        .where(Account.status == "active", AccountRole.role == Role.admin.value)
    )
    if exclude is not None:
        query = query.where(Account.id != exclude)
    result = await db.execute(query)
    return set(result.scalars().all())


async def _assert_not_last_admin(db: AsyncSession, account: Account) -> None:
    """Refuse a change that would leave nobody able to administer the system.

    There is no password-reset-by-email and no console. Losing the last admin means
    exec'ing into the container with a Python shell to repair it, so this is worth
    blocking rather than warning about.
    """
    if not await _active_admin_ids(db, exclude=account.id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This is the only remaining administrator. Grant admin to another active account first.",
        )


async def _replace_manual_roles(db: AsyncSession, account: Account, roles: list[str], granted_by: str) -> None:
    await db.execute(delete(AccountRole).where(AccountRole.account_id == account.id, AccountRole.source == _MANUAL))
    for role in roles:
        db.add(AccountRole(account_id=account.id, role=role, source=_MANUAL, granted_by=granted_by))
    await db.flush()


@router.get("", response_model=list[AccountSummaryOut], dependencies=[Depends(require(Permission.ACCOUNT_READ))])
async def list_accounts(db: AsyncSession = Depends(get_db)) -> list[AccountSummaryOut]:
    result = await db.execute(select(Account).order_by(Account.created_at))
    return [_to_out(account) for account in result.scalars().all()]


@router.post(
    "",
    response_model=AccountSummaryOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=_ACCOUNT_WRITE,
)
async def create(
    payload: AccountCreateRequest,
    principal: Principal = Depends(current_principal),
    db: AsyncSession = Depends(get_db),
) -> AccountSummaryOut:
    email = payload.email.strip().lower()

    existing = await db.execute(select(Account.id).where(Account.email == email))
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="An account with that email already exists")

    roles = _validate_roles(payload.roles) or [Role.viewer.value]

    try:
        account, _ = await create_account(
            db,
            email=email,
            display_name=payload.display_name,
            password=payload.password,
            roles=roles,
        )
        # granted_by isn't set by create_account, which has no notion of a caller.
        await _replace_manual_roles(db, account, roles, granted_by=principal.account.id)
        await db.commit()
    except IntegrityError as exc:
        # The check above and the insert are two statements, and a second request for
        # the same address can land between them (#134). uq_account_tenant_email is the
        # arbiter; the loser gets the answer the check would have given it.
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="An account with that email already exists") from exc
    await db.refresh(account, ["roles", "identities"])

    audit(
        AuditAction.ACCOUNT_CREATED,
        target_type="account",
        target_id=account.id,
        email=account.email,
        roles=roles,
    )
    logger.info("account created", extra={"account_id": account.id, "email": account.email})
    return _to_out(account)


@router.get(
    "/{account_id}",
    response_model=AccountSummaryOut,
    dependencies=[Depends(require(Permission.ACCOUNT_READ))],
)
async def get_account(account_id: str, db: AsyncSession = Depends(get_db)) -> AccountSummaryOut:
    return _to_out(await _get_or_404(db, account_id))


@router.patch(
    "/{account_id}",
    response_model=AccountSummaryOut,
    dependencies=_ACCOUNT_WRITE,
)
async def update_account(
    account_id: str,
    payload: AccountUpdateRequest,
    principal: Principal = Depends(current_principal),
    db: AsyncSession = Depends(get_db),
) -> AccountSummaryOut:
    account = await _get_or_404(db, account_id)
    is_self = account.id == principal.account.id
    events: list[tuple[AuditAction, dict]] = []
    ended: list[tuple[uuid.UUID, uuid.UUID]] = []

    if payload.display_name is not None:
        account.display_name = payload.display_name.strip()

    if payload.roles is not None:
        roles = _validate_roles(payload.roles)
        previous = sorted({row.role for row in account.roles})

        if roles != previous:
            # Self-demotion is blocked outright rather than guarded by the last-admin
            # check: an admin removing their own admin role in a two-admin system
            # passes that check and still locks themselves out of this page.
            if is_self and Role.admin.value in previous and Role.admin.value not in roles:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="You cannot remove your own administrator role. Ask another administrator to do it.",
                )
            if Role.admin.value in previous and Role.admin.value not in roles:
                await _assert_not_last_admin(db, account)

            await _replace_manual_roles(db, account, roles, granted_by=principal.account.id)
            events.append((AuditAction.ACCOUNT_ROLES_CHANGED, {"before": previous, "after": roles}))

    if payload.status is not None and payload.status != account.status:
        if payload.status not in _VALID_STATUSES:
            raise HTTPException(status_code=422, detail=f"Unknown status: {payload.status}")

        if payload.status == "disabled":
            if is_self:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="You cannot disable your own account.",
                )
            await _assert_not_last_admin(db, account)

            account.status = "disabled"
            # Synchronous and complete. A disabled operator still holding a valid
            # session cookie or API token is precisely what disabling exists to stop;
            # letting those expire on their own is not an answer anyone accepts. That
            # includes one being minted right now: it carries the generation this moves
            # past, so re-enabling the account does not bring it back either.
            await end_all_credentials(db, account.id)
            # And every standing order the account holds ends, in every organization, in this
            # transaction: enabled again, the account finds them stopped (docs/auth-design.md).
            # The account row was read with no lock, and `end_all_credentials` moves it with a
            # plain UPDATE of columns no key holds. A run that is starting holds its order's row,
            # which the stop waits on, while its run row's reference to this account takes only
            # FOR KEY SHARE on it, which neither of those blocks. A `lock=True` on the read above,
            # or any FOR UPDATE of the account before this, would make those two wait on each other.
            ended = await orders.end_for_account(db, account.id)
            events.append((AuditAction.ACCOUNT_DISABLED, {"email": account.email}))
        else:
            account.status = "active"
            events.append((AuditAction.ACCOUNT_ENABLED, {"email": account.email}))

    await db.commit()

    # The records come straight after the commit, before anything that can fail: what is committed
    # is recorded. Nothing here reads what the refresh below loads.
    if payload.display_name is not None and not events:
        events.append((AuditAction.ACCOUNT_UPDATED, {"changed": ["display_name"]}))

    for action, metadata in events:
        audit(action, target_type="account", target_id=account.id, **metadata)
    # One record for each order the disable ended, in the trail of the organization it lives in.
    # The disable stands whatever happens to these: `audit` logs a write it could not make
    # ("audit write failed", with the action) and never raises. A record in another organization's
    # trail carries no address or browser of the administrator, who may have no place there; the
    # request id stays, to join it to the disable.
    for organization, order_id in ended:
        elsewhere = set_client(NO_CLIENT) if organization != principal.tenant_id else None
        try:
            audit(
                AuditAction.AGENT_ORDER_STOPPED,
                target_type=ORDER_TARGET,
                target_id=str(order_id),
                actor=system_actor_for(organization),
                reason=orders.ACCOUNT_DISABLED,
                author_account_id=account.id,
            )
        finally:
            if elsewhere is not None:
                reset_client(elsewhere)

    await db.refresh(account, ["roles"])
    return _to_out(account)


async def _clear_sign_in_budget(email: str) -> None:
    """Clear the second step where sign-in counts it, even when the administrator switched organizations."""
    async with session_for_tenant(IDENTITY_RESOLUTION_TENANT_ID) as counts:
        await _clear_second_step(counts, email)
        await counts.commit()


@router.post(
    "/{account_id}/reset-password",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=_ACCOUNT_WRITE,
)
async def reset_password(
    account_id: str,
    payload: PasswordResetRequest,
    principal: Principal = Depends(current_principal),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Administrative password reset — the only account recovery path, since there is
    no mail transport to send a reset link through. It ends every session and API token
    the account holds and removes its passkeys: what a reset after a break-in has to end."""
    account = await _get_or_404(db, account_id, lock=True)
    # Your own password changes on My Account, which asks for the current one. Here it would not:
    # a session that was taken over could set a password its owner does not know.
    if account.id == principal.account.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You cannot reset your own password here. Use Change password on My Account, which asks for the current one.",
        )

    result = await db.execute(select(AuthIdentity).where(AuthIdentity.account_id == account.id, AuthIdentity.provider == "local"))
    identity = result.scalar_one_or_none()
    if identity is None:
        raise HTTPException(status_code=422, detail="That account has no password identity to reset")

    new_hash = hash_password(payload.new_password)
    # Everything that authenticated with the old password dies with it. An attacker
    # who prompted the reset by locking someone out shouldn't keep their foothold —
    # including a sign-in, token mint or tenant switch in flight as this commits, and a
    # password change in flight, which is refused rather than written over this one. The
    # generation moves first, so the account row's lock orders this against that change.
    await end_all_credentials(db, account.id)
    # So do the account's passkeys (#955, ruled 2026-12-09). A passkey signs in by itself, so
    # one added by whoever held the password would outlive a reset that left it. Removed in
    # this transaction, under the account row's lock taken above: a passkey sign-in takes that
    # lock before it reads the key, so it either committed first (its session is revoked
    # above) or waits and then finds no passkey. The owner adds theirs again on My Account.
    removed = passkeys.passkeys_of(account)
    await passkeys.remove(db, removed, end_their_sessions=False)
    identity.secret_hash = new_hash
    identity.password_changed_at = datetime.now(UTC)
    await db.commit()

    audit(
        AuditAction.PASSWORD_RESET,
        target_type="account",
        target_id=account.id,
        email=account.email,
    )
    if removed:
        audit(
            AuditAction.PASSKEY_REMOVED,
            target_type="account",
            target_id=account.id,
            email=account.email,
            removed=len(removed),
            by_administrator=True,
            reason="password_reset",
        )
    logger.warning(
        "password reset by administrator",
        extra={"account_id": account.id, "by": principal.account.id, "passkeys_removed": len(removed)},
    )
    # The second step's count and lock go with the old password (docs/auth-design.md §4.6): this
    # reset is what a locked second step tells its owner to ask for. Every answer in that count
    # followed a password step the old password passed, and the commit above ended every challenge
    # that password earned, so the count limits nobody; left in place, it would refuse the new
    # password's right code until its hour was up. Here because the caller is another
    # administrator's session; the owner's own change keeps the count (see _clear_second_step).
    # After the commit rather than in it: a sign-in finishing its second step holds these rows
    # while it waits for the account row, which this reset held until then, and the two would
    # deadlock. The address lockout's rows stay: they count wrong passwords too.
    await _clear_sign_in_budget(account.email)


@router.delete("/{account_id}/mfa", status_code=204, dependencies=_ACCOUNT_WRITE)
async def remove_second_factor(
    account_id: str,
    principal: Principal = Depends(current_principal),
    db: AsyncSession = Depends(get_db),
) -> None:
    """The lost-phone path (#653). The account's sessions are revoked, and let go of the factor
    (`sessions.identity_id` references it), before its row goes; the next sign-in is the password.
    The removal also holds the account's standing orders, in every organization, until their author
    renews each from a new sign-in."""
    account = await _get_or_404(db, account_id, lock=True)
    if account.id == principal.account.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You cannot remove your own second factor here. Ask another administrator to remove it.",
        )
    identity = mfa.identity_for(account)
    if identity is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="That account has no second factor to remove.")
    await revoke_all_sessions(db, account.id)
    # The account's standing orders are held with the sessions, in every organization, until their
    # author renews each from a new sign-in. Its API tokens are not touched.
    await mark_sign_ins_ended(db, account)
    await db.execute(update(UserSession).where(UserSession.identity_id == identity.id).values(identity_id=None))
    await db.delete(identity)
    await db.commit()
    audit(AuditAction.MFA_REMOVED, target_type="account", target_id=account.id, email=account.email)
    logger.warning("second factor removed by an administrator", extra={"account_id": account.id, "by": principal.account.id})
    # The second step's count and lock were about answers to the factor that is gone. Kept, a lock
    # would refuse the right code of the factor set up next, for what is left of its hour. Removing
    # the factor already lets the password alone sign in, so no count is being forgiven that still
    # stood between a password and a session. Once the removal has committed, as the reset does it.
    await _clear_sign_in_budget(account.email)


@router.delete("/{account_id}/passkeys", status_code=204, dependencies=_ACCOUNT_WRITE)
async def remove_passkeys(
    account_id: str,
    principal: Principal = Depends(current_principal),
    db: AsyncSession = Depends(get_db),
) -> None:
    """A lost or stolen device's path (#955), the way the second factor goes: every passkey on the account, and every
    session it has, end together; the next sign-in is the password. Never one's own here: My Account removes those,
    one at a time. The removal also holds the account's standing orders, in every organization, until their author
    renews each from a new sign-in."""
    account = await _get_or_404(db, account_id, lock=True)
    if account.id == principal.account.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You cannot remove your own passkeys here. Remove them under My Account › Passkeys.",
        )
    found = passkeys.passkeys_of(account)
    if not found:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="That account has no passkeys to remove.")
    await revoke_all_sessions(db, account.id)
    # As the second factor's removal does: the standing orders are held with the sessions. My Account's
    # removal of one's own passkey holds no order.
    await mark_sign_ins_ended(db, account)
    await passkeys.remove(db, found, end_their_sessions=False)
    await db.commit()
    audit(
        AuditAction.PASSKEY_REMOVED,
        target_type="account",
        target_id=account.id,
        email=account.email,
        removed=len(found),
        by_administrator=True,
    )
    logger.warning(
        "passkeys removed by an administrator",
        extra={"account_id": account.id, "by": principal.account.id, "count": len(found)},
    )
