"""What LoonInspect.app's shell may ask of its own backend without a user session (#1089, #1116).

The shell has no session. It starts the backend, and before it installs an update it asks one
thing: whether a collection run is in progress, and on which connection, because the confirmation
names it (*A collection run is in progress on <connection>…*). A count would need nothing; a
connection's name is the organization's data. So the question carries a proof only the shell can
present: the secret it made for this start of the backend and handed it in the environment
(`LOONINSPECT_SHELL_TOKEN`, as it hands `ENCRYPTION_KEY`), sent back in one header and compared in
constant time. Without it the answer is 403 and nothing else, not even a count. On a container,
which has no shell, the route is not there (404). docs/macos-app.md, *What the shell may be told
without a session*, is the decision and what each caller on the Mac can learn.

Before a managed update it asks one thing more, with the same proof: that no new collection run
starts while the person decides whether to quit (`app.core.work_hold`). That is a lease it renews,
and the answer names what is still running once nothing more can start.
"""

from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Header, HTTPException, Response, status
from sqlalchemy import ColumnElement, or_, select

from app.core import work_hold
from app.core.config import settings
from app.core.database import session_for_tenant
from app.core.runs import (
    LOCK_CATALOG,
    LOCK_DEVICE_REFRESH,
    LOCK_DEVICE_SWEEP,
    LOCK_RE_EMIT,
    STATUS_RUNNING,
    held_collection_runs,
    performed_runs,
)
from app.core.security import tokens_equal
from app.core.tenant_jobs import operational_tenant_ids
from app.models.schema import MdmConnection, Run
from app.schemas.runs import ShellRunOut, ShellRunsOut

router = APIRouter(prefix="/api/shell", tags=["system"])

# Set by the shell for each start of the backend (macos Supervisor.backendEnvironment), never by an operator.
SHELL_TOKEN_VARIABLE = "LOONINSPECT_SHELL_TOKEN"
SHELL_TOKEN_HEADER = "X-LoonInspect-Shell-Token"
REFUSED = "Only LoonInspect.app's own shell asks this, with the token it gave this server when it started it."


RESPONSES = {
    status.HTTP_403_FORBIDDEN: {"description": REFUSED},
    status.HTTP_404_NOT_FOUND: {"description": "Not LoonInspect.app: a container has no shell to ask."},
}
# What a quit would end, for a managed update: the collection runs, and the two a person starts by hand.
WAITED_FOR = (LOCK_DEVICE_SWEEP, LOCK_CATALOG, LOCK_RE_EMIT, LOCK_DEVICE_REFRESH)


def _only_the_shell(token: str | None) -> None:
    if settings.instance_kind != "mac-app":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")
    expected = os.environ.get(SHELL_TOKEN_VARIABLE, "")
    # An empty secret proves nothing: a server started without one answers no one.
    if not expected or not token or not tokens_equal(token, expected):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=REFUSED)


async def _running(tenant_id: uuid.UUID, *which: ColumnElement[bool]) -> list[ShellRunOut]:
    async with session_for_tenant(tenant_id) as db:
        rows = await db.execute(
            select(Run.id, Run.lock_class, Run.started_at, MdmConnection.name)
            .join(MdmConnection, MdmConnection.id == Run.mdm_connection_id)
            .where(Run.status == STATUS_RUNNING, *which)
        )
        return [
            ShellRunOut(job_id=row.id, connection_name=row.name, lock_class=row.lock_class, started_at=row.started_at)
            for row in rows
        ]


def _oldest_first(found: list[ShellRunOut]) -> ShellRunsOut:
    return ShellRunsOut(runs=sorted(found, key=lambda run: run.started_at))


@router.get("/runs-in-progress", response_model=ShellRunsOut, responses=RESPONSES)
async def runs_in_progress(
    response: Response, token: str | None = Header(default=None, alias=SHELL_TOKEN_HEADER)
) -> ShellRunsOut:
    """The collection runs this server is performing now (each device sweep and catalog refresh that
    a stop would end as interrupted), for LoonInspect.app's shell before it installs an update.

    Session-less, and refused without the shell's token for this start of the server: a signed-in
    page is refused too, since it reads runs from `/api/runs` with its own permissions. An empty
    list is the answer for no run, never a refusal.
    """
    _only_the_shell(token)
    response.headers["Cache-Control"] = "no-store"
    found: list[ShellRunOut] = []
    for tenant_id, run_ids in held_collection_runs().items():
        # Still its own: a row another process reclaimed is not one a quit here would stop.
        found += await _running(tenant_id, Run.id.in_(run_ids))
    return _oldest_first(found)


@router.post("/hold-new-runs", response_model=ShellRunsOut, responses=RESPONSES)
async def hold_new_runs(response: Response, token: str | None = Header(default=None, alias=SHELL_TOKEN_HEADER)) -> ShellRunsOut:
    """Hold new collection runs, scheduled and started by hand, for the next 30 seconds, and answer
    with the ones still in progress. For LoonInspect.app's shell while a managed update waits: it
    asks again every few seconds, and a hold it stops renewing ends by itself.

    Read from the runs' own rows, so a run that was committed and has not begun is named. The answer
    also names a re-emit and one computer's update, which a quit would end as well. A webhook run,
    which takes seconds, is not. 503 when a run is still being started, or the hold ran out: ask again.
    """
    _only_the_shell(token)
    response.headers["Cache-Control"] = "no-store"
    work_hold.hold()
    if not await work_hold.settled():
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="A run is still being started. Ask again.")
    # A run whose process stopped reporting is not in progress: the next acquisition reclaims it. One this
    # process performs is, whatever its heartbeat says: after the Mac sleeps, that is as old as the sleep.
    recent = Run.heartbeat_at >= datetime.now(UTC) - timedelta(seconds=settings.run_stale_after_seconds)
    alive = or_(recent, Run.id.in_(performed_runs()))
    found: list[ShellRunOut] = []
    for tenant_id in await operational_tenant_ids():
        found += await _running(tenant_id, Run.lock_class.in_(WAITED_FOR), alive)
    if not work_hold.held():  # the reading outlasted the lease, so something may have started meanwhile
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="The hold ran out. Ask again.")
    return _oldest_first(found)


@router.delete("/hold-new-runs", status_code=status.HTTP_204_NO_CONTENT, responses=RESPONSES)
async def release_new_runs(token: str | None = Header(default=None, alias=SHELL_TOKEN_HEADER)) -> None:
    """End that hold now. Schedules pick up at the next minute."""
    _only_the_shell(token)
    work_hold.release()
