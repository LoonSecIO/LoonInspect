"""The gate on every request: who is asking, and what they are allowed to do.

Owns the default-deny check each route inherits from app.main — the public-path allowlist, the
session cookie and its CSRF pair, bearer API tokens, the grant an agent's run reads under, and
`require(...)`, the dependency a route names its permissions with. It authenticates and scopes;
it decides no policy. Passwords are hashed and secrets minted in app.core.security, permissions
defined in app.core.permissions, token strings parsed in app.core.tokens, a run's grant made
and ended in app.core.run_grant, the tenant binding that row-level security reads set in
app.core.database, and the sign-in and setup routes served by app.api.auth. The design is
docs/auth-design.md; a path added to the allowlist here is the one edit in this file that can expose
the API.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TypeVar

from fastapi import Depends, HTTPException, Request, Response, status
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from starlette._utils import get_route_path

from app.core import mfa, passkeys, run_grant
from app.core.audit import AuditAction, audit
from app.core.config import settings
from app.core.context import Actor, set_actor
from app.core.database import bound_tenant_id, get_db, rebind_tenant
from app.core.permissions import Permission, permissions_for
from app.core.security import generate_token, hash_token, tokens_equal
from app.core.tenancy import set_tenant_id
from app.core.tokens import parse_token
from app.models.schema import (
    Account,
    AccountTenant,
    AgentOrder,
    ApiToken,
    ApiTokenTenant,
    FeatureFlag,
    SessionTenant,
    Tenant,
    UserSession,
)

logger = logging.getLogger(__name__)

SESSION_COOKIE = "loon_session"
CSRF_COOKIE = "loon_csrf"
CSRF_HEADER = "X-CSRF-Token"

# An object identity inside an ASGI scope, never a header a network client can forge.
# MCP credentials may reach ordinary API routes only through the audited MCP adapter.
MCP_DISPATCH_MARKER = object()

_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

# Writing last_seen_at on literally every request turns a page load into a dozen
# UPDATEs. Refreshing at most this often keeps the sliding window accurate to within
# a minute, which is far finer than any sane idle timeout needs.
_SESSION_TOUCH_INTERVAL = timedelta(seconds=60)

# Routes reachable without a session. Everything not listed here is denied, so adding
# a router can't accidentally expose it — but *adding to this set* is the one change
# that can, which is why it's a single visible list rather than per-route decorators.
_PUBLIC_EXACT = frozenset(
    {
        "/api/health",
        "/api/auth/status",
        "/api/auth/setup",
        "/api/auth/login",
        # The second sign-in step (#653) carries a challenge token, not a session.
        "/api/auth/login/mfa",
        # A passkey sign-in (#955): a challenge that names nobody, and the answer that mints the session.
        "/api/auth/login/passkey/options",
        "/api/auth/login/passkey",
        # Logout stays public so it works with an already-expired session — clearing
        # cookies should never itself require a valid one.
        "/api/auth/logout",
        # LoonInspect.app's shell, which has no session, before it installs an update (#1089).
        # Exempt from session auth, not unauthenticated: the route itself refuses any caller
        # without the token the shell gave this start of the server (app.api.shell).
        "/api/shell/runs-in-progress",
        # The same shell, the same token, before a managed update asks the person to quit (#1116).
        "/api/shell/hold-new-runs",
    }
)

# All a session reaches while the tenant's policy asks its account for a second factor it lacks (#653):
# who it is, and enrolment (logout is public): a code, or a passkey, which answers too (#955). Pinned in
# tests/test_auth.py like the allowlist above.
_ENROLMENT_EXACT = frozenset(
    {
        "/api/auth/me",
        "/api/auth/mfa",
        "/api/auth/mfa/enrol",
        "/api/auth/mfa/confirm",
        "/api/auth/passkeys",
        "/api/auth/passkeys/options",
    }
)
MFA_ENROLMENT_REQUIRED = (
    "Your administrator requires two-step sign-in for this account. Set it up on My Account; nothing else opens until then."
)

# Webhooks authenticate with their own per-connection credential rather than a session
# (see docs/auth-design.md §4.7 and app.api.webhooks). Exempt from session auth, not
# unauthenticated.
_PUBLIC_PREFIXES = ("/webhooks/",)

# FastAPI's generated docs enumerate the entire API surface, which is free
# reconnaissance for anyone who can reach the port. A signed-in admin's browser sends
# the session cookie, so Swagger still works for them.
_PROTECTED_NON_API = frozenset({"/docs", "/redoc", "/openapi.json"})


_PUBLIC_PAGE = "looninspect_public_page"
_Endpoint = TypeVar("_Endpoint", bound=Callable)


def public_page(endpoint: _Endpoint) -> _Endpoint:
    """Mark a route that serves the SPA shell and its static files: there has to be a
    login page to log in from. Never for a route that reads tenant data."""
    setattr(endpoint, _PUBLIC_PAGE, True)
    return endpoint


def as_utc(value: datetime | None) -> datetime | None:
    """Re-attach UTC to a datetime read back from the database.

    A no-op on Postgres, which has a real timezone type and returns aware values from
    `DateTime(timezone=True)`. Kept because it costs nothing and every comparison
    against a stored timestamp already routes through it — session expiry, the sliding
    refresh, the lockout check — so removing it would be a wide edit that trades a
    guaranteed-aware value for an assumed one.
    """
    if value is None:
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def is_public_path(path: str) -> bool:
    if path in _PUBLIC_EXACT:
        return True
    return path.startswith(_PUBLIC_PREFIXES)


def is_public_request(request: Request) -> bool:
    """Judged on the path the router matched (``root_path`` stripped), so the gate and the
    router cannot read two different paths. Outside the allowlist only a route marked
    ``public_page`` is open, and never for an API, MCP or generated-docs path."""
    path = get_route_path(request.scope)
    if is_public_path(path):
        return True
    if path.startswith(("/api/", "/mcp/")) or path == "/mcp" or path in _PROTECTED_NON_API:
        return False
    return getattr(request.scope.get("endpoint"), _PUBLIC_PAGE, False)


@dataclass(frozen=True, slots=True)
class Principal:
    account: Account
    # Resolved once at authentication rather than recomputed per check, so token scope
    # narrowing is applied in exactly one place and can't be forgotten by a caller.
    permissions: frozenset[Permission]
    auth_method: str  # "session" | "api_token" | "agent_run"
    session: UserSession | None = None
    token: ApiToken | None = None
    # Switched sessions and tokens issued there act for that tenant while their row
    # and account stay home; their credential index carries both tenant identifiers.
    acting_tenant_id: uuid.UUID | None = None
    # The tenant's policy asks this session's account for a second factor it has not
    # enrolled (#653); `authenticate` then opens only `_ENROLMENT_EXACT`. Never set on a token,
    # nor on an agent's run, which is refused outright while its session owes one.
    mfa_enrolment_required: bool = False

    @property
    def tenant_id(self) -> uuid.UUID:
        """The tenant this caller acts for.

        Taken from the credential rather than the account, because the credential is
        what the request actually presented — a session or token that outlives a move
        between tenants must keep acting for the one it was issued under until it is
        replaced, not silently follow the account. A switched session (#36) is a new
        credential issued for the target tenant, which is why switching reissues rather
        than mutates.
        """
        if self.acting_tenant_id is not None:
            return self.acting_tenant_id
        credential = self.session or self.token
        return credential.tenant_id if credential is not None else self.account.tenant_id

    @property
    def home_tenant_id(self) -> uuid.UUID:
        """The tenant the account row lives in."""
        return self.account.tenant_id


def session_expiry(now: datetime) -> datetime | None:
    """None when the operator configured an unlimited lifetime — the session then has
    no passive timer, though revocation still applies."""
    if settings.session_lifetime_seconds == 0:
        return None
    return now + timedelta(seconds=settings.session_lifetime_seconds)


async def create_session(
    db: AsyncSession,
    account: Account,
    *,
    identity_id: str | None,
    auth_method: str = "password",
    factor_verified_at: datetime | None = None,
    ip: str | None = None,
    user_agent: str | None = None,
    acting_tenant_id: uuid.UUID | None = None,
    credential_generation: int | None = None,
) -> tuple[UserSession, str]:
    """Returns the persisted session and the raw cookie value, which is the only time
    the raw token exists — only its hash is stored.

    `acting_tenant_id` (#36) mints a session that acts for another tenant while its row
    lives in the bound one — the switch; the index records both halves. The caller has
    checked the membership.

    `credential_generation` is the account's generation as it stood when the credential
    this session is minted from was checked: read before the password was verified, carried
    in the second-step challenge, or the switched session's own. A containment that commits
    while this session is being written has moved the account past it, and the session is
    then refused on first use (`account_for_session`). None takes the account's as loaded,
    for an account created in this transaction."""
    now = datetime.now(UTC)
    raw_token = generate_token()

    session = UserSession(
        token_hash=hash_token(raw_token),
        account_id=account.id,
        identity_id=identity_id,
        auth_method=auth_method,
        factor_verified_at=factor_verified_at,
        csrf_token=generate_token(),
        ip=ip,
        user_agent=(user_agent or "")[:512] or None,
        created_at=now,
        last_seen_at=now,
        expires_at=session_expiry(now),
        credential_generation=account.credential_generation if credential_generation is None else credential_generation,
    )
    db.add(session)
    await db.flush()
    # The one lookup that may cross tenants (#35): which tenant this credential acts
    # for, written beside the row it points to, in the same transaction, into a table
    # that holds a hash and a tenant id and nothing else. The cascade from the session
    # row takes it away again.
    home = bound_tenant_id(db)
    acting = acting_tenant_id or home
    db.add(SessionTenant(token_hash=session.token_hash, tenant_id=acting, home_tenant_id=home if acting != home else None))
    await db.flush()
    return session, raw_token


async def act_as_tenant(db: AsyncSession, tenant_id: uuid.UUID) -> None:
    """Narrow the request from the resolution scope to the tenant a credential names —
    the context every later session reads from, and the session already open."""
    set_tenant_id(tenant_id)
    await rebind_tenant(db, tenant_id)


FACTOR_VERIFICATION_WINDOW = timedelta(minutes=5)
RECENT_FACTOR_REQUIRED = (
    "Confirm this change with a recent sign-in. Sign in again with an existing passkey, "
    "authenticator code or recovery code, then change your password or sign-in methods within five minutes. "
    "If you lost your factor, ask another administrator to reset it."
)


async def lock_active_session(db: AsyncSession, principal: Principal) -> tuple[Account, UserSession]:
    """Lock and reread the home account, then its source session, through the caller's credential write.

    Refused as `account_for_session` refuses it: a session minted under a generation the account has
    since left (a disable, an administrator's reset or a password change committed after this request
    authenticated) is not one to change factors or switch tenants from. Under the account lock no
    containment can commit until this request does, so the generation read here is the one it writes."""
    if principal.session is None:
        raise HTTPException(status_code=401, detail="Not authenticated")
    await act_as_tenant(db, principal.home_tenant_id)
    account = await db.get(Account, principal.account.id, with_for_update=True, populate_existing=True)
    session = await db.get(UserSession, principal.session.id, with_for_update=True, populate_existing=True)
    now = datetime.now(UTC)
    if (
        account is None
        or account.status != "active"
        or session is None
        or session.account_id != account.id
        or session.revoked_at is not None
        or (session.expires_at is not None and as_utc(session.expires_at) <= now)
        or session.credential_generation != account.credential_generation
    ):
        raise HTTPException(status_code=401, detail="Not authenticated")
    return account, session


async def lock_account_as_signed_in(db: AsyncSession, principal: Principal) -> Account:
    """Lock and reread the home account through the caller's write, and refuse it (401) as
    `account_for_session` refuses a session: the account is not active, or it has moved past the
    generation the session signed in under (a disable, an administrator's reset or a password
    change committed after this request authenticated). Under the account lock no disable can
    commit until this request does. Leaves `db` bound to the tenant the caller acts for.

    Unlike `lock_active_session`, the session's own row is not asked. An administrator's removal of
    a second factor or passkeys ends the session and moves no generation, and what a press it
    overtook writes is held by its own check (`order_standing` holds a standing order kept so)."""
    generation = principal.session.credential_generation if principal.session is not None else None
    await act_as_tenant(db, principal.home_tenant_id)
    account = await db.get(Account, principal.account.id, with_for_update=True, populate_existing=True)
    await act_as_tenant(db, principal.tenant_id)
    if account is None or account.status != "active" or account.credential_generation != generation:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return account


async def authorize_factor_change(db: AsyncSession, principal: Principal) -> None:
    """Lock the home account and session through a password or factor change.

    A first factor needs no previous proof. Tenant policy decides who must enrol. Once
    enrolled, every account needs recent proof, including emergency access accounts.
    """
    # The same session can survive a password change. Refreshing it under lock must
    # not carry a request that checked the previous password into the new generation.
    checked_generation = principal.session.credential_generation if principal.session is not None else None
    account, session = await lock_active_session(db, principal)
    if session.credential_generation != checked_generation:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    if not (mfa.confirmed(account) or passkeys.passkeys_of(account)):
        return
    now = datetime.now(UTC)
    verified = as_utc(session.factor_verified_at)
    if verified is not None and now - FACTOR_VERIFICATION_WINDOW < verified <= now:
        return
    logger.warning(
        "credential change requires a recent sign-in with an existing factor",
        extra={"account_id": account.id, "reason": "recent_factor_required", "detail": RECENT_FACTOR_REQUIRED},
    )
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=RECENT_FACTOR_REQUIRED)


async def tenants_for_session_token(db: AsyncSession, raw_token: str) -> tuple[uuid.UUID, uuid.UUID] | None:
    """(acting, home) for a session cookie, from the unscoped index (#36), or None if the
    cookie names nothing. Home is where the session row and the account live; acting is
    the tenant the request is served in. Equal for every ordinary login."""
    result = await db.execute(
        select(SessionTenant.tenant_id, SessionTenant.home_tenant_id).where(SessionTenant.token_hash == hash_token(raw_token))
    )
    row = result.first()
    if row is None:
        return None
    acting, home = row
    return acting, home or acting


async def memberships_for(db: AsyncSession, account: Account) -> list[tuple[Tenant, list[str]]]:
    """The tenants an account may act for, home first, each with the roles it holds
    there (#36). `tenants` and `account_tenants` are outside row-level security, so this
    answers under any scope."""
    home = await db.get(Tenant, account.tenant_id)
    out: list[tuple[Tenant, list[str]]] = []
    if home is not None:
        out.append((home, sorted({row.role for row in account.roles})))
    rows = (
        await db.execute(
            select(Tenant, AccountTenant.roles)
            .join(AccountTenant, AccountTenant.tenant_id == Tenant.id)
            .where(AccountTenant.account_id == account.id, AccountTenant.tenant_id != account.tenant_id)
            .order_by(Tenant.slug)
        )
    ).all()
    out.extend((tenant, sorted(roles or [])) for tenant, roles in rows)
    return out


async def membership_roles(db: AsyncSession, account: Account, tenant_id: uuid.UUID) -> list[str] | None:
    """The roles an account holds in `tenant_id`, or None when it holds no membership
    there. The home tenant's roles are the account's own."""
    if tenant_id == account.tenant_id:
        return sorted({row.role for row in account.roles})
    row = (
        await db.execute(
            select(AccountTenant.roles).where(AccountTenant.account_id == account.id, AccountTenant.tenant_id == tenant_id)
        )
    ).scalar_one_or_none()
    return None if row is None else sorted(row or [])


async def tenant_for_session_token(db: AsyncSession, raw_token: str) -> uuid.UUID | None:
    """The tenant a session cookie acts for, from the unscoped index, or None if the
    cookie names no live session anywhere. Indistinguishable from a revoked or expired
    one to the caller: both are a 401 with nothing said."""
    result = await db.execute(select(SessionTenant.tenant_id).where(SessionTenant.token_hash == hash_token(raw_token)))
    return result.scalar_one_or_none()


async def tenant_for_api_token(db: AsyncSession, secret_hash: str) -> uuid.UUID | None:
    result = await db.execute(select(ApiTokenTenant.tenant_id).where(ApiTokenTenant.token_hash == secret_hash))
    return result.scalar_one_or_none()


async def tenants_for_api_token(db: AsyncSession, secret_hash: str) -> tuple[uuid.UUID, uuid.UUID] | None:
    """(acting, home) for an API token, with NULL home preserving existing credentials."""
    row = (
        await db.execute(
            select(ApiTokenTenant.tenant_id, ApiTokenTenant.home_tenant_id).where(ApiTokenTenant.token_hash == secret_hash)
        )
    ).first()
    if row is None:
        return None
    acting, home = row
    return acting, home or acting


async def revoke_session(db: AsyncSession, session: UserSession) -> None:
    session.revoked_at = datetime.now(UTC)


def scoped_permissions(
    account: Account, scopes: list[str] | None, *, roles: Iterable[str] | None = None
) -> frozenset[Permission]:
    """Effective permissions for a token: the owner's set, optionally narrowed.

    Always an intersection, never a union. A token cannot outrank its owner, and a
    token minted while its owner was an Admin silently loses that reach the moment the
    account is demoted — the scopes list is a ceiling request, not a grant.
    """
    granted = permissions_for(roles if roles is not None else (row.role for row in account.roles))
    if not scopes:
        return granted

    requested: set[Permission] = set()
    for value in scopes:
        try:
            requested.add(Permission(value))
        except ValueError:
            # A scope from an older release that no longer exists. Dropping it degrades
            # to less access, which is the safe direction to fail.
            continue

    return frozenset(granted & requested)


async def revoke_all_tokens(db: AsyncSession, account_id: str) -> None:
    """Companion to revoke_all_sessions for account deactivation. Token auth already
    refuses a non-active account, so this is belt-and-braces — but SCIM deprovisioning
    is expected to sever credentials outright, not merely stop honouring them."""
    await db.execute(
        update(ApiToken)
        .where(ApiToken.account_id == account_id, ApiToken.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC))
    )


async def revoke_all_sessions(db: AsyncSession, account_id: str) -> None:
    """Used on password change, account disable, and (once SCIM lands) deprovisioning.

    A deactivated operator holding a live cookie is the exact scenario deactivation
    exists to prevent, so this has to be synchronous with the status change rather
    than left to expiry.

    On its own it ends only the sessions committed before it ran: under READ COMMITTED an
    UPDATE cannot touch a row inserted after it. A containment pairs it with
    `next_credential_generation`, which ends the ones still being written.
    """
    await db.execute(
        update(UserSession)
        .where(UserSession.account_id == account_id, UserSession.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC))
    )


async def mark_sign_ins_ended(db: AsyncSession, account: Account) -> None:
    """An administrator's removal of this account's second factor, or of its passkeys, ends every
    session the account has (`revoke_all_sessions`, by the same caller in the same transaction).
    This marks the account with the latest moment any of those sessions was made.

    A standing order is not a session, so the revocation alone would leave one standing on a
    sign-in that has just been ended. `order_standing` holds an order kept or last renewed from a
    session made at or before the mark, in every organization, until its author renews it from a
    new sign-in. The mark is the latest of now, the newest session the account has (a clock set
    back can have put one later than now) and the mark as it stood, so it never moves back.

    Not a containment: it moves no credential generation and touches no API token. The caller
    holds the account row's lock, which a session's row waits on, and commits."""
    newest = await db.scalar(select(func.max(UserSession.created_at)).where(UserSession.account_id == account.id))
    moments = (datetime.now(UTC), newest, account.sessions_ended_at)
    account.sessions_ended_at = max(as_utc(moment) for moment in moments if moment is not None)


async def next_credential_generation(db: AsyncSession, account_id: str, *, expected: int | None = None) -> int | None:
    """Move the account to its next credential generation and return it.

    Every session and token carries the generation it was minted under, and authentication
    refuses one that is not the account's. So this ends, in one statement, every credential
    the account holds *and* every one still being minted from a sign-in, a mint or a switch
    that authenticated before it: those carry the generation they read, which this has just
    left behind. `revoke_all_sessions` and `revoke_all_tokens` alone end only rows already
    committed.

    Call it before anything else the containment writes. It takes the account row's lock
    until commit, so two containments of one account — a password change racing an
    administrator's reset — run one after the other, and the one that commits second writes
    the password that stays.

    `expected` makes it conditional: None comes back when the account has already moved past
    the generation the caller authenticated at, because another containment committed while
    this request ran.
    """
    statement = update(Account).where(Account.id == account_id)
    if expected is not None:
        statement = statement.where(Account.credential_generation == expected)
    result = await db.execute(
        statement.values(credential_generation=Account.credential_generation + 1)
        .returning(Account.credential_generation)
        .execution_options(synchronize_session=False)
    )
    return result.scalar_one_or_none()


async def end_all_credentials(db: AsyncSession, account_id: str) -> None:
    """Disable and an administrator's password reset: every session and API token the
    account holds stops working, including any being minted right now."""
    await next_credential_generation(db, account_id)
    await revoke_all_sessions(db, account_id)
    await revoke_all_tokens(db, account_id)


def set_session_cookies(response: Response, raw_token: str, csrf_token: str) -> None:
    max_age = settings.session_lifetime_seconds or None

    response.set_cookie(
        SESSION_COOKIE,
        raw_token,
        max_age=max_age,
        httponly=True,
        secure=settings.secure_cookies,
        samesite="lax",
        path="/",
    )
    # Readable by JavaScript on purpose: the SPA has to echo it back in a header, which
    # is what proves the request came from our own page rather than a cross-site form.
    response.set_cookie(
        CSRF_COOKIE,
        csrf_token,
        max_age=max_age,
        httponly=False,
        secure=settings.secure_cookies,
        samesite="lax",
        path="/",
    )


def clear_session_cookies(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")


async def resolve_session(db: AsyncSession, raw_token: str) -> UserSession | None:
    """The live session a cookie names, bound to the tenant its row lives in — see
    `resolve_acting_session` for the acting tenant a switched session serves (#36)."""
    resolved = await resolve_acting_session(db, raw_token)
    return resolved[0] if resolved is not None else None


async def resolve_acting_session(db: AsyncSession, raw_token: str) -> tuple[UserSession, uuid.UUID] | None:
    """The live session a cookie names, in the tenant it acts for.

    Two reads on purpose (#35). The request arrived bound to the identity-resolution
    scope, which is only wide enough to *find* a credential's tenant; the unscoped index
    answers that, the session is rebound to the tenant it named, and only then is the
    tenant-scoped row read. A cookie from a second tenant resolves the same way a first
    tenant's does, and a cookie nobody issued resolves to nothing at all.
    """
    tenants = await tenants_for_session_token(db, raw_token)
    if tenants is None:
        return None
    acting, home = tenants
    # The row lives at home (#36); the request is rebound to the acting tenant by
    # `authenticate` once the principal is built.
    await act_as_tenant(db, home)

    result = await db.execute(select(UserSession).where(UserSession.token_hash == hash_token(raw_token)))
    session = result.scalar_one_or_none()
    if session is None or session.revoked_at is not None:
        return None

    expires_at = as_utc(session.expires_at)
    if expires_at is not None and expires_at <= datetime.now(UTC):
        return None

    return session, acting


async def account_for_session(db: AsyncSession, session: UserSession) -> Account | None:
    """The account a session may still act as, or None if it may not.

    Split out from _authenticate_session because a live session and an account allowed
    to use it are two different questions, and answering the second one in two places
    is how they drifted: /api/auth/status used to call resolve_session alone and report
    a disabled account as signed in, while every real route revoked the same cookie.

    The consequence is left to the caller. _authenticate_session revokes; auth_status
    only reports, because a public probe should not carry a write. Note this cannot
    move into resolve_session itself — logout resolves deliberately without caring
    whether the account is still active, and must keep clearing a disabled user's
    cookie.

    A session minted under an earlier credential generation may not either: a sign-in or
    a switch that authenticated before a disable, a password change or an administrator's
    reset, and wrote its row after it. The account and the session's generation are read in
    one statement, so a password change that carries the caller's own session forward
    commits wholly before or wholly after this read, never between its two halves.
    """
    row = (
        await db.execute(
            select(Account, UserSession.credential_generation)
            .join(UserSession, UserSession.account_id == Account.id)
            .where(UserSession.id == session.id)
            .execution_options(populate_existing=True)
        )
    ).first()
    if row is None:
        return None
    account, generation = row
    if account.status != "active":
        return None
    if generation != account.credential_generation:
        logger.warning(
            "session refused: it was signed in while the account's password was being changed or reset, or the "
            "account disabled, and that ended it; if its owner did not sign in at that moment, read the audit "
            "trail's sign-ins around the change",
            extra={"account_id": account.id, "session_id": session.id},
        )
        return None
    return account


def _verify_csrf(request: Request, session: UserSession) -> None:
    supplied = request.headers.get(CSRF_HEADER, "")
    if not supplied or not tokens_equal(supplied, session.csrf_token):
        logger.warning(
            "csrf check failed",
            extra={"http": {"method": request.method, "path": request.url.path}},
        )
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid CSRF token")


async def authenticate(request: Request, response: Response, db: AsyncSession = Depends(get_db)) -> None:
    """Global dependency: every route is denied unless is_public_path() says otherwise.

    Declared with Depends(get_db) rather than opening its own session so FastAPI's
    dependency cache hands the *same* session to the route below — one session per
    request, not two. The cost is constructing a session object on public requests
    too, which is negligible because SQLAlchemy doesn't acquire a connection until the
    first query.

    The Response parameter is FastAPI's per-request sub-response: headers set on it
    are merged into whatever the route returns, which is how the sliding-session
    cookie re-issue (see _authenticate_session) reaches the browser.
    """
    # A request that carries a run's grant is judged as that and as nothing else: before the
    # public list, and never by the bearer or the session path, whatever else it carries. No
    # request from the network has the key (app.core.run_grant).
    carried = run_grant.RUN_GRANT_KEY in request.scope
    if not carried and is_public_request(request):
        return

    header = request.headers.get("authorization", "")
    if carried:
        principal = await _authenticate_run(db, request)
    elif header[:7].lower() == "bearer ":
        principal = await _authenticate_bearer(db, header[7:].strip())
    else:
        principal = await _authenticate_session(db, request, response)

    if principal is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")

    if (
        principal.token is not None
        and Permission.MCP_CONNECT.value in (principal.token.scopes or [])
        and request.scope.get("looninspect.mcp_dispatch") is not MCP_DISPATCH_MARKER
    ):
        raise HTTPException(403, "MCP connection credentials can only be used through the MCP endpoint.")

    # CSRF is a cookie problem specifically: the browser attaches cookies to
    # cross-site requests on its own, but never an Authorization header. Requiring the
    # token here would be pure friction for the macOS client and CI.
    if principal.auth_method == "session" and request.method not in _SAFE_METHODS:
        _verify_csrf(request, principal.session)

    if principal.mfa_enrolment_required and get_route_path(request.scope) not in _ENROLMENT_EXACT:
        logger.info("refused until two-step sign-in is set up on My Account", extra={"account_id": principal.account.id})
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=MFA_ENROLMENT_REQUIRED)

    request.state.principal = principal

    # The acting tenant, now that it is known. Until this line the request has been
    # scoped to whatever was wide enough to find the credential; from here it is
    # scoped to the tenant that credential names, in the context every later session
    # reads from *and* in the session already open for this request.
    tenant_id = principal.tenant_id
    set_tenant_id(tenant_id)
    await rebind_tenant(db, tenant_id)

    if carried:
        # A run's read has the run's own actor already, set when its grant was found live so that
        # a refused read's log lines carry it too: never the account's, whose reads these are not.
        pass
    elif principal.token is not None:
        set_actor(
            Actor(
                type="api_token",
                id=principal.token.id,
                # Names both the token and its owner: an audit line saying only "a
                # token did this" leaves the reader with more work than it saved.
                label=f"{principal.account.email} via token {principal.token.name!r}",
                tenant_id=tenant_id,
                account_id=principal.account.id,
            )
        )
    else:
        set_actor(
            Actor(
                type="account",
                id=principal.account.id,
                label=principal.account.email,
                tenant_id=tenant_id,
                account_id=principal.account.id,
            )
        )


# Why a run's read was refused, as the container log says it: what happened, then the next check.
_RUN_REFUSALS = {
    "not_live": "it named an agent run that is not in progress; nothing was read. A run that ended reads nothing more, "
    "so a repeat of this line is a fault in LoonInspect: report it with this request id",
    "not_dispatched": "it did not come through LoonInspect's own tool dispatch; nothing was read and the run is ended. "
    "This is a fault in LoonInspect: report it with this request id",
    "second_credential": "it also carried an Authorization or Cookie header, and a run's read carries neither; nothing "
    "was read and the run is ended. This is a fault in LoonInspect: report it with this request id",
    "deadline": "the run's time to read is up, by its own timer or by the server's clock passing the expiry its "
    "agent.run.started record names. A run's own clock stops it first, so check AI Activity for a run that did not end, "
    "and whether the server slept or its clock was set forward",
    "incomplete": "the run names no permission to read with, or neither a session nor a standing order, or both; "
    "nothing was read. This is a fault in LoonInspect: report it with this request id",
    "session_ended": "the session that asked has ended: its person signed out or switched organization, it expired, or "
    "an administrator removed the sign-in method it used. The person signs in and asks again",
    "inactive": "the account that asked is no longer active. Check its status in Settings > Accounts",
    "generation": "the account's password was changed or reset, or the account disabled, after the run began. Read the "
    "audit trail's account.* events around this time; the person asks again from a new sign-in",
    "membership": "the account no longer holds a membership in the organization the run reads. No page grants one yet: "
    "whoever runs this deployment restores it, and the person asks again",
    "no_permissions": "the account now holds none of the read permissions the agent's tools need. Check its roles in "
    "Settings > Accounts",
    "second_factor_owed": "the organization now requires two-step sign-in and this account has not set it up. The "
    "person sets it up on My Account and asks again",
}
# The same for a standing order's run, where the cause or the next check is the order's. Nobody asked,
# so nobody asks again: the order is asked again when it is next due, once what stopped it is put right.
_ORDER_REFUSALS = {
    "order_ended": "its standing order is gone, stopped, paused or expired, or was renewed after a password change "
    "or reset made since the run began; nothing was read. The order's state and its expiry say which; its author "
    "renews it or keeps the question again",
    "setting_off": "standing orders are turned off for this organization; nothing was read. An administrator turns them on again",
    "session_ended": "an administrator removed the second factor or the passkeys of the account that kept the "
    "standing order, which ended every sign-in the account had, the one the order was kept or last renewed from "
    "among them; nothing was read. The audit trail's auth.mfa.removed or auth.passkey.removed entry says when and "
    "who; the order waits until its author renews it from a new sign-in",
    "inactive": "the account that kept the standing order is no longer active. Check its status in Settings > Accounts",
    "generation": "the password of the account that kept the standing order was changed or reset after the order was "
    "kept or last renewed. Read the audit trail's account.* events around this time; the order waits until its "
    "author renews it from a new sign-in",
    "membership": "the account that kept the standing order no longer holds a membership in the organization the "
    "order reads. No page grants one yet: whoever runs this deployment restores it",
    "no_permissions": "the account that kept the standing order now holds none of the read permissions the order "
    "was kept with. Check its roles in Settings > Accounts",
    "second_factor_owed": "the organization requires two-step sign-in, and the sign-in the standing order was kept "
    "or last renewed from does not answer that: it used none, or its author has since removed the passkey it "
    "used. Its author sets one up on My Account, signs in with it and renews the order",
}


def order_refusal(reason: str) -> str:
    """Why a standing order's run reads nothing, as the container log says it."""
    return _ORDER_REFUSALS.get(reason) or _RUN_REFUSALS[reason]


def _refuse_run(reason: str, grant: run_grant.RunGrant | None = None) -> HTTPException:
    """Log why a run's read is refused, end the grant if the request carried a live one, and
    hand back the 401 to raise. The answer says nothing: the log line is the diagnostic."""
    if grant is not None:
        run_grant.end(grant)
    of_an_order = grant is not None and grant.order_id is not None
    logger.warning(
        "agent run's read refused: %s",
        order_refusal(reason) if of_an_order else _RUN_REFUSALS[reason],
        extra={
            "reason": reason,
            "run_id": str(grant.run_id) if grant is not None else None,
            "account_id": grant.account_id if grant is not None else None,
            "run_ended": grant is not None,
            **({"order_id": str(grant.order_id)} if of_an_order else {}),
        },
    )
    return HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")


async def _authenticate_run(db: AsyncSession, request: Request) -> Principal:
    """The principal of a read an agent's run makes, or a refusal.

    The grant is an object in this process (app.core.run_grant); this decides, on every read,
    whether it still stands. Memory first: the object is a live run's, it came through the
    dispatch and with no other credential, its time is not up, and the request is a GET to a
    route the run's tools name, as the router matched it. Then the database, at the account's
    home: the session the person asked from, the account and its credential generation, its
    membership and roles where the run reads, and the second-factor policy. A standing order's
    run has no session: its order is reread in the session's place (`order_standing`).

    Nothing is written. A run's reads are not its person's activity, so the session is not
    touched or slid, and no row is revoked. Every 401 given to a live grant ends it, so a
    membership given back a moment later does not revive the run; the 403 for a route off the
    list does not. The principal names no session and no token: every check that asks for
    either refuses it."""
    grant = run_grant.live(request.scope.get(run_grant.RUN_GRANT_KEY))
    if grant is None:
        raise _refuse_run("not_live")
    # From here every line this read logs is the run's own, a refusal's included.
    set_actor(grant.actor())
    if request.scope.get("looninspect.mcp_dispatch") is not MCP_DISPATCH_MARKER:
        raise _refuse_run("not_dispatched", grant)
    if "authorization" in request.headers or "cookie" in request.headers:
        raise _refuse_run("second_credential", grant)
    if run_grant.expired(grant):
        raise _refuse_run("deadline", grant)
    behind = run_grant.stands_on(grant)
    if not grant.permissions or behind is None:
        raise _refuse_run("incomplete", grant)

    route = request.scope.get("route")
    if not run_grant.route_allowed(request.method, route):
        # No tool asks for this today, so a tool was added or loosened without its route. The
        # run goes on: this read is refused, as a missing permission would refuse it.
        named = getattr(route, "path", None) or request.url.path
        logger.warning(
            "agent run's read refused: the route is not one the agent's tools name; add it to the run's routes "
            "with the tool that asks for it, or remove the tool",
            extra={"run_id": str(grant.run_id), "http": {"method": request.method, "path": named}},
        )
        audit(
            AuditAction.AUTHZ_DENIED,
            outcome="failure",
            target_type="endpoint",
            target_id=named,
            actor=grant.actor(),
            method=request.method,
            reason="agent_run_route",
        )
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=run_grant.ROUTE_REFUSED)

    if behind == "order":
        account, permissions, refused = await order_standing(db, grant)
        if refused is not None:
            raise _refuse_run(refused, grant)
    else:
        # The session and the account live at home, as for a session's own request.
        await act_as_tenant(db, grant.home_tenant_id)
        row = (
            await db.execute(
                select(Account, UserSession)
                .join(UserSession, UserSession.account_id == Account.id)
                .where(UserSession.id == grant.session_id)
                .execution_options(populate_existing=True)
            )
        ).first()
        account, session = row if row is not None else (None, None)
        now = datetime.now(UTC)
        if (
            session is None
            or account.id != grant.account_id
            or session.revoked_at is not None
            or (session.expires_at is not None and as_utc(session.expires_at) <= now)
        ):
            raise _refuse_run("session_ended", grant)

        # The generation the run began under, not the session's as it stands: a person's own
        # password change carries their session forward with the account, and must still end the run.
        roles, refused = await _standing(db, account, grant.credential_generation, grant.acting_tenant_id)
        if refused is not None:
            raise _refuse_run(refused, grant)
        if session.credential_generation != account.credential_generation:
            raise _refuse_run("generation", grant)

        # Always an intersection, and an empty one is refused here: not every route a run reads
        # asks for a permission of its own.
        permissions = permissions_for(roles) & grant.permissions
        if not permissions:
            raise _refuse_run("no_permissions", grant)
        if await mfa.enrolment_required(db, account, roles, grant.acting_tenant_id, session.auth_method):
            raise _refuse_run("second_factor_owed", grant)

    principal = Principal(
        account=account,
        permissions=permissions,
        auth_method=run_grant.ACTOR_TYPE,
        # Always named, as for a token: with no session and no token, `tenant_id` would
        # otherwise fall back to the account's home.
        acting_tenant_id=grant.acting_tenant_id,
    )
    return principal


async def order_facts(db: AsyncSession, order_id: uuid.UUID):
    """What a standing order's grant is made from, read in the organization `db` is bound to: the
    author's account and its home, and the credential generation and read permissions the row
    holds. None when that organization has no such order. For the order's entry in
    app.core.run_grant alone, which then asks `order_standing` of what it made."""
    held = select(AgentOrder.account_id, AgentOrder.home_tenant_id, AgentOrder.credential_generation, AgentOrder.permissions)
    return (await db.execute(held.where(AgentOrder.id == order_id))).first()


async def order_standing(db: AsyncSession, grant: run_grant.RunGrant) -> tuple[Account | None, frozenset[Permission], str | None]:
    """May a run that stands on an order still read? The author's account and the permissions the
    read may use, or the reason it may not.

    The order is to this run what the asking session is to a person's: reread at every read, and
    asked the same way before the grant is made, so nothing is granted that the next read would
    refuse. First the order's organization, in one statement: the row is there (row-level security
    shows it only where it lives), it is this account's, it is active and not expired, it holds
    the credential generation the grant recorded, and the organization's switch for standing
    orders is on. Then the account's home, as for a session: the account and its generation, its
    membership and roles where the order reads, and the second-factor policy, asked of the
    sign-in the order was kept or last renewed from. Two bindings and so two statements, and no
    gap between them matters: a generation only rises, so an account that holds the grant's at
    the second read held it at the first.

    Between the account's own standing and its permissions comes what a session is asked by its
    own row: has the sign-in been ended? An administrator's removal of the author's second factor
    or passkeys ends every session the account has and marks the account (`mark_sign_ins_ended`), and an
    order kept or last renewed from a session made at or before that mark reads nothing, whatever
    the policy and in every organization, until its author renews it from a session made since.

    Nothing is written, and `db` is left bound to the account's home; the caller binds it next."""
    no = (None, frozenset())
    await act_as_tenant(db, grant.acting_tenant_id)
    setting = select(FeatureFlag.enabled).where(FeatureFlag.key == run_grant.ORDER_SETTING).scalar_subquery()
    order = (
        await db.execute(
            select(
                AgentOrder.account_id,
                AgentOrder.home_tenant_id,
                AgentOrder.state,
                AgentOrder.expires_at,
                AgentOrder.credential_generation,
                AgentOrder.auth_method,
                AgentOrder.session_created_at,
                setting.label("setting"),
            ).where(AgentOrder.id == grant.order_id)
        )
    ).first()
    if (
        order is None
        or order.account_id != grant.account_id
        or order.home_tenant_id != grant.home_tenant_id
        or order.state != "active"
        or as_utc(order.expires_at) <= datetime.now(UTC)
        or order.credential_generation != grant.credential_generation
    ):
        return *no, "order_ended"
    if not order.setting:
        return *no, "setting_off"

    await act_as_tenant(db, grant.home_tenant_id)
    account = (
        await db.execute(select(Account).where(Account.id == grant.account_id).execution_options(populate_existing=True))
    ).scalar_one_or_none()
    roles, refused = await _standing(db, account, grant.credential_generation, grant.acting_tenant_id)
    if refused is not None:
        return *no, refused
    # The sign-in the order stands in for was ended with every other the account had. Both sides
    # go through `as_utc`, as every comparison with a stored time does.
    ended = account.sessions_ended_at
    if ended is not None and as_utc(order.session_created_at) <= as_utc(ended):
        return *no, "session_ended"
    # The grant's are the order's, so a role gained since the keep adds nothing until a renewal.
    permissions = permissions_for(roles) & grant.permissions
    if not permissions:
        return *no, "no_permissions"
    if await mfa.enrolment_required(db, account, roles, grant.acting_tenant_id, order.auth_method):
        return *no, "second_factor_owed"
    return account, permissions, None


async def _authenticate_session(db: AsyncSession, request: Request, response: Response) -> Principal | None:
    raw_token = request.cookies.get(SESSION_COOKIE)
    if not raw_token:
        return None

    resolved = await resolve_acting_session(db, raw_token)
    if resolved is None:
        return None
    session, acting = resolved

    account = await account_for_session(db, session)
    if account is None:
        # The session outlived the account's ability to use it. Revoke rather than
        # merely rejecting, so a re-enabled account doesn't resurrect old cookies.
        await revoke_session(db, session)
        await db.commit()
        return None

    # A switched session's permissions are the membership's, read now rather than at
    # the switch (#36): a membership removed after the switch ends the session on the
    # next request, the same way a disabled account does — fail closed, revoke, never
    # fall back to the home roles.
    roles = await membership_roles(db, account, acting)
    if roles is None:
        await revoke_session(db, session)
        await db.commit()
        return None

    now = datetime.now(UTC)
    if now - as_utc(session.last_seen_at) > _SESSION_TOUCH_INTERVAL:
        session.last_seen_at = now
        session.expires_at = session_expiry(now)
        await db.commit()

        # The slide has to reach the browser too. Advancing expires_at is worthless
        # once the cookie's own Max-Age — stamped at login — runs out, because the
        # browser then stops presenting a token the server would still accept (#124).
        # Re-issuing here, on the same cadence as the touch above, keeps the cookie's
        # clock in lockstep with the session's at a cost of at most one Set-Cookie
        # per minute per session. Both cookies, always: loon_csrf carries the same
        # Max-Age, and refreshing only loon_session would leave mutations failing
        # CSRF an hour in while reads sail on. Skipped when the lifetime is 0 — the
        # login-time cookies are already browser-session cookies with no clock to
        # wind. (Routes that return a Response object directly bypass FastAPI's
        # sub-response header merge, so a re-issue can miss one; the SPA's next
        # ordinary request carries it, well inside any permitted lifetime.)
        if settings.session_lifetime_seconds != 0:
            set_session_cookies(response, raw_token, session.csrf_token)

    return Principal(
        account=account,
        permissions=permissions_for(roles),
        auth_method="session",
        session=session,
        acting_tenant_id=acting if acting != session.tenant_id else None,
        mfa_enrolment_required=await mfa.enrolment_required(db, account, roles, acting, session.auth_method),
    )


async def _standing(
    db: AsyncSession, account: Account | None, generation: int | None, acting: uuid.UUID
) -> tuple[list[str] | None, str | None]:
    """May a credential of this generation still act for this account in this organization?

    The roles the account holds there, or the reason it may not: `inactive`, `generation` (the
    account was disabled or its password changed or reset after the credential was made) or
    `membership`. Asked in that order, and the membership is read only when the first two pass.
    What follows a refusal is the caller's: a token is revoked, and an agent's run ends."""
    if account is None or account.status != "active":
        return None, "inactive"
    if generation != account.credential_generation:
        return None, "generation"
    roles = await membership_roles(db, account, acting)
    if roles is None:
        return None, "membership"
    return roles, None


async def _authenticate_bearer(db: AsyncSession, raw: str) -> Principal | None:
    parsed = parse_token(raw)
    if parsed is None:
        return None

    # The token and owner stay at home, including tokens issued while switched to
    # another organization. Only the index names where the credential may act.
    secret_hash = hash_token(parsed.secret)
    tenants = await tenants_for_api_token(db, secret_hash)
    if tenants is None:
        return None
    acting, home = tenants
    await act_as_tenant(db, home)

    token = await db.get(ApiToken, parsed.token_id)
    if token is None or token.revoked_at is not None:
        return None

    # Constant-time even though the id lookup already succeeded: without it, the
    # comparison leaks how much of a guessed secret was correct.
    if not tokens_equal(token.token_hash, secret_hash):
        return None

    now = datetime.now(UTC)
    expires_at = as_utc(token.expires_at)
    if expires_at is not None and expires_at <= now:
        return None

    # One statement for the account and the token's generation, as for a session
    # (`account_for_session`): a password change carries live tokens to the next generation
    # in the transaction that moves the account, and a read between the two halves would
    # end a token the change meant to keep.
    row = (
        await db.execute(
            select(Account, ApiToken.credential_generation)
            .join(ApiToken, ApiToken.account_id == Account.id)
            .where(ApiToken.id == token.id)
            .execution_options(populate_existing=True)
        )
    ).first()
    account, generation = row if row is not None else (None, None)
    roles, refused = await _standing(db, account, generation, acting)
    if refused is not None:
        if refused == "generation":
            # Minted by a session that authenticated before the account was disabled or its
            # password changed or reset, and written after: the containment never saw the row.
            logger.warning(
                "API token refused and revoked: it was created while the account's password was being changed or "
                "reset, or the account disabled; read the audit trail's token.created events around that change "
                "for who created it",
                extra={"account_id": account.id, "token_id": token.id},
            )
        # Revoked, not just refused, so it leaves the token list and the posture count. Like a
        # switched browser session, a grant whose membership was removed stays revoked even if
        # that membership is later granted again.
        token.revoked_at = now
        await db.commit()
        return None

    if token.last_used_at is None or now - as_utc(token.last_used_at) > _SESSION_TOUCH_INTERVAL:
        token.last_used_at = now
        await db.commit()

    principal = Principal(
        account=account,
        permissions=scoped_permissions(account, token.scopes, roles=roles),
        auth_method="api_token",
        token=token,
        acting_tenant_id=acting,
    )
    # MCP also calls this resolver directly before reading organization consent.
    # Finish all token writes at home before moving the session and context together.
    await act_as_tenant(db, acting)
    return principal


def current_principal(request: Request) -> Principal:
    """For routes that need the caller. Populated by authenticate(), so reaching a
    route without it means the route was wrongly allowlisted as public."""
    principal = getattr(request.state, "principal", None)
    if principal is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    return principal


def principal_permissions(principal: Principal) -> frozenset[Permission]:
    return principal.permissions


def require(*permissions: Permission) -> Callable[[Request], Principal]:
    """Build a dependency asserting the caller holds *every* listed permission.

    Authentication is already guaranteed by the global dependency, so this only
    answers the authorization question — and returns 403 rather than 401, since the
    caller is known and re-authenticating wouldn't help.
    """

    def dependency(request: Request) -> Principal:
        principal = current_principal(request)
        granted = principal_permissions(principal)
        missing = sorted(permission.value for permission in permissions if permission not in granted)

        if missing:
            logger.warning(
                "permission denied",
                extra={
                    "account_id": principal.account.id,
                    "email": principal.account.email,
                    "missing_permissions": missing,
                    "http": {"method": request.method, "path": request.url.path},
                },
            )
            audit(
                AuditAction.AUTHZ_DENIED,
                outcome="failure",
                target_type="endpoint",
                target_id=request.url.path,
                method=request.method,
                missing_permissions=missing,
            )
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions")

        return principal

    return dependency


def require_session(detail: str) -> Callable[[Request], Principal]:
    """Build a dependency refusing an API token: the route answers a signed-in browser session only.

    For an act that would leave a credential behind the token that did it: an account it created
    with a password it chose, a role it granted, a password it reset, a second factor it removed.
    Revoking a leaked token has to stay a containment action (docs/auth-design.md §4.3), the rule
    token minting and password changes already follow. `detail` is the sentence the caller reads.
    """

    def dependency(request: Request) -> Principal:
        principal = current_principal(request)
        if principal.auth_method != "session":
            logger.warning(
                "session-only route refused an API token",
                extra={
                    "account_id": principal.account.id,
                    "email": principal.account.email,
                    "http": {"method": request.method, "path": request.url.path},
                },
            )
            audit(
                AuditAction.AUTHZ_DENIED,
                outcome="failure",
                target_type="endpoint",
                target_id=request.url.path,
                method=request.method,
                reason="session_only",
            )
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)
        return principal

    return dependency
