"""A run's grant: how an agent's run reads the API as the person who asked (#1169).

Owns the grant object, the table of live ones, the routes and permissions a run may use, the
grant's lifetime, and the two ways a grant is made: `acting_for`, for the session that asked, and
`acting_for_order`, for a standing order, with nobody signed in. A grant is held in this process:
it has no row and no secret, and nothing that arrives over the network can be one. It does not
judge a request that carries one or read an order's row (app.core.auth, `_authenticate_run` and
`order_standing`), carry one into a request (app.mcp.dispatch, `Dispatcher.read`), start a run
(app.agent.run), or decide when an order's run is due. The design is docs/auth-design.md §4.11.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from fastapi.routing import APIRoute

from app.core.audit import AuditAction, audit
from app.core.context import Actor, get_actor, system_actor_for
from app.core.database import session_for_tenant
from app.core.permissions import Permission
from app.core.tenancy import reset_tenant_id, set_tenant_id

if TYPE_CHECKING:
    from app.core.auth import Principal

logger = logging.getLogger(__name__)

# The ASGI scope key a run's request carries its grant under. An object under a scope key, as
# the MCP dispatch marker is: a network client sends bytes and chooses no key.
RUN_GRANT_KEY = "looninspect.run_grant"
ACTOR_TYPE = "agent_run"
# What the lifetime adds to the run's clock and one tool call: the time between a grant being
# made and its run's clock starting, and a call that began as the clock ran out.
SLACK_SECONDS = 30.0

# Every permission the agent's tools name. A run holds those of them its person held when it
# began, and each call cuts that to what the person holds at that moment.
RUN_PERMISSIONS: frozenset[Permission] = frozenset(
    {
        Permission.APP_READ,
        Permission.AUDIT_READ,
        Permission.CONNECTION_READ,
        Permission.DESTINATION_READ,
        Permission.DEVICE_READ,
        Permission.SYSTEM_READ,
        Permission.VULN_READ,
    }
)
# Every route the agent's tools ask for, as the router declares it. Written out, not derived:
# a tool that asks for another route is refused until a person adds the route here, and
# tests/test_run_grant.py fails until this list and the tools agree. Matched against the route
# the router chose, never the path's text: `/api/devices/export.csv` fits the text of
# `/api/devices/{device_id}` and is another route.
RUN_ROUTES: frozenset[tuple[str, str]] = frozenset(
    ("GET", path)
    for path in (
        "/api/alerts",
        "/api/applications",
        "/api/catalog",
        "/api/changes",
        "/api/devices",
        "/api/devices/{device_id}",
        "/api/devices/{device_id}/history",
        "/api/devices/{device_id}/history/point",
        "/api/evidence/report",
        "/api/mdm/connections",
        "/api/outbox",
        "/api/posture",
        "/api/posture/registry",
        "/api/runs",
        "/api/runs/{job_id}",
        "/api/runs/{job_id}/log",
        "/api/system/update-status",
        "/api/system/version",
        "/api/vulnerabilities/status",
        "/api/vulnerabilities/{vuln_id}",
    )
)

ROUTE_REFUSED = "An agent run can read only through the routes its tools name."
SESSION_ONLY = "Only a signed-in session can ask the agent."
NO_READ_PERMISSIONS = "This account holds none of the read permissions the agent's tools need."

# The organization's switch for standing orders, as its feature-flag row is keyed (ruled
# 2026-12-20). Named here by its text. The registry holds the same key
# (`app.core.feature_flags.AGENT_STANDING_ORDERS_FLAG`), and the routes that keep and renew an
# order read it there. It is off until an administrator turns it on, and off no order's grant is made.
ORDER_SETTING = "agent_standing_orders"
NOT_THE_WORKER = "A standing order's run is started only by a scheduled job acting for one organization."


class RunRefused(Exception):
    """No run starts for this caller. `reason` is a word for a log; `detail` is the sentence the person reads."""

    def __init__(self, reason: str, detail: str) -> None:
        super().__init__(detail)
        self.reason = reason
        self.detail = detail


class OrderNotGranted(Exception):
    """No run starts for this standing order. `reason` is a word for the caller to keep and
    `detail` the sentence the log says. Neither is an answer to anyone: no person asked."""

    def __init__(self, reason: str, detail: str) -> None:
        super().__init__(detail)
        self.reason = reason
        self.detail = detail


@dataclass(frozen=True, slots=True, eq=False)
class RunGrant:
    """What one run may read as, fixed when the run begins.

    It names its person, the organization they acted in, what stands behind it, the account's
    credential generation, the permissions it may use, and when it stops. Behind a person's
    run is the session they asked from, and the generation is that session's at that moment.
    Behind a standing order's run is the order, and the generation is the one its row held
    when the run began. A grant names one of the two and never both (`stands_on`). Every call
    rereads the account and that session or that order; nothing here is trusted to still be
    true. It stops at `deadline`, a reading of the monotonic clock, or at `expires_at`,
    the same moment on the wall clock to the whole second the start's audit record names,
    whichever a read meets first. The monotonic clock stands still while the host sleeps and
    the wall clock can be set, so neither alone bounds a run; a clock set forward ends one early."""

    run_id: uuid.UUID
    account_id: str
    email: str  # for the actor's label, as it stood when the run began
    home_tenant_id: uuid.UUID
    acting_tenant_id: uuid.UUID
    session_id: str | None
    credential_generation: int
    permissions: frozenset[Permission]
    deadline: float
    expires_at: datetime
    order_id: uuid.UUID | None = None

    def actor(self) -> Actor:
        """The actor of each read this run makes. Its type is set here and its label is built
        from the account's email and the run's id, so no name a person typed is in either."""
        return Actor(
            type=ACTOR_TYPE,
            id=str(self.run_id),
            label=f"{self.email} via agent run {self.run_id}",
            tenant_id=self.acting_tenant_id,
            account_id=self.account_id,
        )


# The grants of runs in progress, by run. A request is a run's only when the object it carries
# is the one held here: a copy, or one built anywhere but `acting_for`, is not. One process
# serves (app.serve), and a run and its reads are in it together.
_live: dict[uuid.UUID, RunGrant] = {}


def _now() -> float:
    return time.monotonic()


def _wall_now() -> datetime:
    return datetime.now(UTC)


def lifetime_seconds() -> float:
    """How long a grant lasts: the run's clock, one tool call and the slack. Both are read
    from the run's own module when asked, which holds the tool timeout under the name it gives
    each call, so a change to either moves this with it. Imported here because the run imports
    the dispatcher, which imports the sign-in, which imports this module."""
    from app.agent import run

    return run.RUN_SECONDS + run.TOOL_TIMEOUT_SECONDS + SLACK_SECONDS


def stands_on(grant: RunGrant) -> str | None:
    """What stands behind the grant: `session` for a person's run, `order` for a standing order's.
    None when it names both or neither. Neither way of making a grant does that, and the sign-in
    refuses one that does."""
    if bool(grant.session_id) == (grant.order_id is not None):
        return None
    return "session" if grant.order_id is None else "order"


def live(value: object) -> RunGrant | None:
    """`value` if it is the grant of a run in progress, else None."""
    if isinstance(value, RunGrant) and _live.get(value.run_id) is value:
        return value
    return None


def expired(grant: RunGrant) -> bool:
    """Whether either clock says the grant's time is up."""
    return _now() >= grant.deadline or _wall_now() >= grant.expires_at


def end(grant: RunGrant) -> None:
    """The run is over, or a call of its was refused: nothing reads as this grant again."""
    if _live.get(grant.run_id) is grant:
        del _live[grant.run_id]


def route_allowed(method: str, route: object) -> bool:
    """Whether a run may make this request: a GET, to a route on the list, as the router matched it."""
    return method == "GET" and isinstance(route, APIRoute) and (method, route.path) in RUN_ROUTES


@contextmanager
def acting_for(principal: Principal, run_id: uuid.UUID) -> Iterator[RunGrant]:
    """Let the run `run_id` read as `principal` until the block ends or the lifetime is up.

    Only a signed-in session may ask (`RunRefused` otherwise), and only one that holds at
    least one permission the tools need. The start is handed to the audit trail before the
    grant exists, so before any read; as with every audit record, a write that fails is
    logged and stops nothing. One grant serves one answer: a follow-up question is a new
    request from the person's session and gets a grant of its own."""
    session = principal.session
    if principal.auth_method != "session" or session is None:
        raise RunRefused("not_a_session", SESSION_ONLY)
    if principal.mfa_enrolment_required:
        from app.core.auth import MFA_ENROLMENT_REQUIRED

        raise RunRefused("second_factor_owed", MFA_ENROLMENT_REQUIRED)
    permissions = frozenset(principal.permissions) & RUN_PERMISSIONS
    if not permissions:
        raise RunRefused("no_read_permissions", NO_READ_PERMISSIONS)
    if run_id in _live:
        raise ValueError("this run already holds a grant")

    lifetime, deadline, expires_at = _clocks()
    grant = RunGrant(
        run_id=run_id,
        account_id=principal.account.id,
        email=principal.account.email,
        home_tenant_id=principal.home_tenant_id,
        acting_tenant_id=principal.tenant_id,
        session_id=session.id,
        credential_generation=session.credential_generation,
        permissions=permissions,
        deadline=deadline,
        expires_at=expires_at,
    )
    asker = Actor(
        type="account",
        id=grant.account_id,
        label=grant.email,
        tenant_id=grant.acting_tenant_id,
        account_id=grant.account_id,
    )
    _record_start(grant, lifetime, asker)
    _live[run_id] = grant
    try:
        yield grant
    finally:
        end(grant)


@asynccontextmanager
async def acting_for_order(order_id: uuid.UUID, run_id: uuid.UUID) -> AsyncIterator[RunGrant]:
    """Let the run `run_id` read as the author of the standing order `order_id`, with nobody
    signed in, until the block ends or the lifetime is up.

    For the worker alone. It takes no person, account, role or permission: whom the run reads as,
    and with what, comes from the order's row, read in the organization the calling job acts for.
    Any caller but a scheduled job acting for one organization is refused (`OrderNotGranted`)
    before anything is read; a request's actor is an account, a token or a run, never that.

    The grant is made only if a read through it would be answered at this moment: what is made
    from the row is asked of `order_standing`, the function every later read asks, so the two
    cannot differ. Its permissions are the row's, cut to the roles the author holds now. The
    reads are made on a session of its own, and the caller's session and organization are left
    as they were. Nothing is written but the start record, under the system actor for the
    organization, naming the order and its author; then the grant exists, as in `acting_for`.
    A refusal is logged once here with its word, and the word is the caller's to keep."""
    job = get_actor()
    if job.type != "system" or job.tenant_id is None:
        raise OrderNotGranted("not_the_worker", NOT_THE_WORKER)
    if run_id in _live:
        raise ValueError("this run already holds a grant")
    from app.core import auth  # the sign-in imports this module

    organization = job.tenant_id
    lifetime, deadline, expires_at = _clocks()
    author, account, refused = None, None, "order_ended"
    bound = set_tenant_id(organization)
    try:
        async with session_for_tenant(organization) as db:
            row = await auth.order_facts(db, order_id)
            if row is not None:
                author = row.account_id
                made = RunGrant(
                    run_id=run_id,
                    account_id=row.account_id,
                    email="",  # the account's, once it is read
                    home_tenant_id=row.home_tenant_id,
                    acting_tenant_id=organization,
                    session_id=None,
                    credential_generation=row.credential_generation,
                    permissions=frozenset(_READS[value] for value in row.permissions or () if value in _READS),
                    deadline=deadline,
                    expires_at=expires_at,
                    order_id=order_id,
                )
                account, permissions, refused = await auth.order_standing(db, made)
    finally:
        reset_tenant_id(bound)  # the checks read at the author's home; the job goes on where it was
    if refused is not None:
        detail = auth.order_refusal(refused)
        logger.warning(
            "standing order's run not started: %s",
            detail,
            extra={"reason": refused, "order_id": str(order_id), "run_id": str(run_id), "account_id": author},
        )
        raise OrderNotGranted(refused, detail)

    if run_id in _live:  # asked again: the reads above gave way to other tasks
        raise ValueError("this run already holds a grant")
    grant = replace(made, email=account.email, permissions=permissions)
    _record_start(
        grant,
        lifetime,
        system_actor_for(organization),
        order_id=str(order_id),
        author_account_id=grant.account_id,
        author=grant.email,
    )
    _live[run_id] = grant
    try:
        yield grant
    finally:
        end(grant)


_READS = {permission.value: permission for permission in RUN_PERMISSIONS}


def _clocks() -> tuple[float, float, datetime]:
    """A new grant's lifetime, its deadline on the monotonic clock, and the same moment on the wall
    clock, to the whole second so the grant's expiry and the one its start record names are one value."""
    lifetime = lifetime_seconds()
    expires_at = (_wall_now() + timedelta(seconds=lifetime)).replace(microsecond=0)
    return lifetime, _now() + lifetime, expires_at


def _record_start(grant: RunGrant, lifetime: float, actor: Actor, **named: str) -> None:
    """Hand the run's start to the audit trail. Called before the grant is registered, so before any read."""
    audit(
        AuditAction.AGENT_RUN_STARTED,
        target_type=ACTOR_TYPE,
        target_id=str(grant.run_id),
        actor=actor,
        permissions=sorted(permission.value for permission in grant.permissions),
        expires_at=grant.expires_at.isoformat().replace("+00:00", "Z"),
        lifetime_seconds=lifetime,
        **named,
    )
