"""A run's grant: how an agent's run reads the API as the person who asked (#1169).

Owns the grant object, the table of live ones, the routes and permissions a run may use, the
grant's lifetime, and `acting_for`, the one way a grant is made. A grant is held in this process:
it has no row and no secret, and nothing that arrives over the network can be one. It does not
judge a request that carries one (app.core.auth, `_authenticate_run`), carry one into a request
(app.mcp.dispatch, `Dispatcher.read`), or start a run (app.agent.run). The design is
docs/auth-design.md §4.11.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from fastapi.routing import APIRoute

from app.core.audit import AuditAction, audit
from app.core.context import Actor
from app.core.permissions import Permission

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


class RunRefused(Exception):
    """No run starts for this caller. `reason` is a word for a log; `detail` is the sentence the person reads."""

    def __init__(self, reason: str, detail: str) -> None:
        super().__init__(detail)
        self.reason = reason
        self.detail = detail


@dataclass(frozen=True, slots=True, eq=False)
class RunGrant:
    """What one run may read as, fixed when the run begins.

    It names its person, the organization they acted in, the session they asked from and the
    account's credential generation at that moment, the permissions it may use, and when it
    stops. Every call rereads the account and that session; nothing here is trusted to still
    be true. It stops at `deadline`, a reading of the monotonic clock, or at `expires_at`,
    the same moment on the wall clock to the whole second the start's audit record names,
    whichever a read meets first. The monotonic clock stands still while the host sleeps and
    the wall clock can be set, so neither alone bounds a run; a clock set forward ends one early."""

    run_id: uuid.UUID
    account_id: str
    email: str  # for the actor's label, as it stood when the run began
    home_tenant_id: uuid.UUID
    acting_tenant_id: uuid.UUID
    session_id: str
    credential_generation: int
    permissions: frozenset[Permission]
    deadline: float
    expires_at: datetime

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

    lifetime = lifetime_seconds()
    # To the whole second, so the grant's expiry and the one the audit record names are one value.
    expires_at = (_wall_now() + timedelta(seconds=lifetime)).replace(microsecond=0)
    grant = RunGrant(
        run_id=run_id,
        account_id=principal.account.id,
        email=principal.account.email,
        home_tenant_id=principal.home_tenant_id,
        acting_tenant_id=principal.tenant_id,
        session_id=session.id,
        credential_generation=session.credential_generation,
        permissions=permissions,
        deadline=_now() + lifetime,
        expires_at=expires_at,
    )
    audit(
        AuditAction.AGENT_RUN_STARTED,
        target_type=ACTOR_TYPE,
        target_id=str(run_id),
        actor=Actor(
            type="account",
            id=grant.account_id,
            label=grant.email,
            tenant_id=grant.acting_tenant_id,
            account_id=grant.account_id,
        ),
        permissions=sorted(permission.value for permission in permissions),
        expires_at=expires_at.isoformat().replace("+00:00", "Z"),
        lifetime_seconds=lifetime,
    )
    _live[run_id] = grant
    try:
        yield grant
    finally:
        end(grant)
