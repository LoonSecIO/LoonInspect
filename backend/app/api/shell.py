"""What LoonInspect.app's shell may ask its own backend without a user session (#1089).

The shell has no session. It starts the backend, and before it installs an update it asks one
thing: whether a collection run is in progress, and on which connection, because the confirmation
names it (*A collection run is in progress on <connection>…*). A count would need nothing; a
connection's name is the organization's data. So the question carries a proof only the shell can
present: the secret it made for this start of the backend and handed it in the environment
(`LOONINSPECT_SHELL_TOKEN`, as it hands `ENCRYPTION_KEY`), sent back in one header and compared in
constant time. Without it the answer is 403 and nothing else, not even a count. On a container,
which has no shell, the route is not there (404). docs/macos-app.md, *What the shell may be told
without a session*, is the decision and what each caller on the Mac can learn.
"""

from __future__ import annotations

import os

from fastapi import APIRouter, Header, HTTPException, Response, status
from sqlalchemy import select

from app.core.config import settings
from app.core.database import session_for_tenant
from app.core.runs import STATUS_RUNNING, held_collection_runs
from app.core.security import tokens_equal
from app.models.schema import MdmConnection, Run
from app.schemas.runs import ShellRunOut, ShellRunsOut

router = APIRouter(prefix="/api/shell", tags=["system"])

# Set by the shell for each start of the backend (macos Supervisor.backendEnvironment), never by an operator.
SHELL_TOKEN_VARIABLE = "LOONINSPECT_SHELL_TOKEN"
SHELL_TOKEN_HEADER = "X-LoonInspect-Shell-Token"
REFUSED = "Only LoonInspect.app's own shell asks this, with the token it gave this server when it started it."


@router.get(
    "/runs-in-progress",
    response_model=ShellRunsOut,
    responses={
        status.HTTP_403_FORBIDDEN: {"description": REFUSED},
        status.HTTP_404_NOT_FOUND: {"description": "Not LoonInspect.app: a container has no shell to ask."},
    },
)
async def runs_in_progress(
    response: Response, token: str | None = Header(default=None, alias=SHELL_TOKEN_HEADER)
) -> ShellRunsOut:
    """The collection runs this server is performing now (each device sweep and catalog refresh that
    a stop would end as interrupted), for LoonInspect.app's shell before it installs an update.

    Session-less, and refused without the shell's token for this start of the server: a signed-in
    page is refused too, since it reads runs from `/api/runs` with its own permissions. An empty
    list is the answer for no run, never a refusal.
    """
    if settings.instance_kind != "mac-app":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")
    expected = os.environ.get(SHELL_TOKEN_VARIABLE, "")
    # An empty secret proves nothing: a server started without one answers no one.
    if not expected or not token or not tokens_equal(token, expected):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=REFUSED)
    response.headers["Cache-Control"] = "no-store"
    found: list[ShellRunOut] = []
    for tenant_id, run_ids in held_collection_runs().items():
        async with session_for_tenant(tenant_id) as db:
            rows = await db.execute(
                select(Run.id, Run.lock_class, Run.started_at, MdmConnection.name)
                .join(MdmConnection, MdmConnection.id == Run.mdm_connection_id)
                # Still its own: a row another process reclaimed is not one a quit here would stop.
                .where(Run.id.in_(run_ids), Run.status == STATUS_RUNNING)
            )
            found += [
                ShellRunOut(job_id=row.id, connection_name=row.name, lock_class=row.lock_class, started_at=row.started_at)
                for row in rows
            ]
    return ShellRunsOut(runs=sorted(found, key=lambda run: run.started_at))
