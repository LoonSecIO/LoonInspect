"""Run now on one collection, against a real Postgres (#582).

The run row is the mutex, and this endpoint takes it in the request like `POST
/connections/{id}/sync` does: a free lock answers `started: true` and the run it took,
which the background task then closes with the collection's own outcome; a held lock
answers `started: false` and the holder's id, queues nothing behind it, and starts no
second run. A webhook collection is still refused. Gated on RUN_DB_TESTS like the other
database-backed suites.
"""

from __future__ import annotations

import json
import os
import uuid as uuidlib

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import delete, func, select

from tests.connection_rows import remove_connections
from tests.jamf_fake import HOST, FakeJamf

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]

ADMIN = ("run-now-admin@example.com", "run-now-admin-password")


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def account(tenant_ready) -> None:
    from app.core.bootstrap import create_account
    from app.core.database import session_for_tenant
    from app.core.tenancy import OPERATIONAL_TENANT_ID
    from app.models.schema import Account, LoginAttempt

    email, password = ADMIN
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        if (await db.execute(select(Account).where(Account.email == email))).scalars().first() is None:
            await create_account(db, email=email, display_name="run-now admin", password=password, roles=("admin",))
        await db.execute(delete(LoginAttempt).where(LoginAttempt.identifier == email))
        await db.commit()


@pytest_asyncio.fixture(loop_scope="session")
async def admin(account):
    from app.main import app

    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://run-now.example.com")
    email, password = ADMIN
    response = await client.post("/api/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, f"login failed: {response.status_code} {response.text}"
    client.headers["X-CSRF-Token"] = client.cookies.get("loon_csrf", "")
    try:
        yield client
    finally:
        await client.aclose()


@pytest_asyncio.fixture(loop_scope="session")
async def collections(db):
    """A Jamf connection with the three default collections, removed with its fleet."""
    from app.core.scheduling import KIND_DEVICE_SWEEP, KIND_WEBHOOK
    from app.mdm.collections import ensure_default_collections
    from app.models.schema import MdmConnection

    connection = MdmConnection(
        name=f"run-now jamf {uuidlib.uuid4().hex[:8]}",
        provider="jamf",
        base_url=HOST,
        credentials_encrypted=json.dumps({"clientId": "client", "clientSecret": "secret"}),
        capability_webhooks=True,
    )
    db.add(connection)
    await db.commit()
    kinds = {row.kind: row.id for row in await ensure_default_collections(db, connection)}
    await db.commit()
    connection_id = connection.id
    try:
        yield connection, kinds[KIND_DEVICE_SWEEP], kinds[KIND_WEBHOOK]
    finally:
        await db.rollback()
        await remove_connections(db, connection_id)
        await db.commit()


async def _runs_on(db, connection_id: int) -> int:
    from app.models.schema import Run

    return (await db.execute(select(func.count(Run.id)).where(Run.mdm_connection_id == connection_id))).scalar_one()


async def test_a_free_lock_starts_a_run_and_the_task_closes_it(admin, db, jamf: FakeJamf, collections) -> None:
    """The 202 names the run it took, and the run is closed by the time the request
    returns — the background task runs inside the ASGI transport. Closed *with the
    result*, not merely closed: a handed-in run is not finished by `run_one_collection`,
    and a bare `finish(ok=True)` would leave the fleet it swept off its own row."""
    from app.core.runs import LOCK_DEVICE_SWEEP, STATUS_SUCCEEDED, TRIGGER_MANUAL
    from app.models.schema import Collection, Run

    _, sweep_id, _ = collections
    accepted = await admin.post(f"/api/mdm/collections/{sweep_id}/run")
    assert accepted.status_code == 202, accepted.text
    body = accepted.json()
    assert (body["collectionId"], body["status"], body["started"]) == (sweep_id, "queued", True)

    run = await db.get(Run, uuidlib.UUID(body["jobId"]))
    assert run is not None
    await db.refresh(run)
    assert (run.collection_id, run.lock_class, run.trigger) == (sweep_id, LOCK_DEVICE_SWEEP, TRIGGER_MANUAL)
    assert run.status == STATUS_SUCCEEDED, f"the run was left {run.status}: the lock is held until the reclaim"
    assert run.device_count >= 2, "the fake tenant is two devices, and the close carries the sweep's counts"
    assert run.actor_label == ADMIN[0]

    collection = await db.get(Collection, sweep_id)
    assert collection is not None
    await db.refresh(collection)
    assert collection.last_run_status == "ok"
    assert collection.last_run_summary["jobId"] == body["jobId"]


async def test_a_run_that_raises_is_closed_failed_and_frees_the_lock(
    admin, db, collections, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The failure path, which is the one that costs something when it is wrong.

    The handler rolls the session back before it finishes the run, and a rollback expires
    every ORM instance in it — so the run the request handed the task is not the object
    `finish` can be given: reading `run.id` off it raises outside the greenlet, the UPDATE
    never runs, and the row sits `running` with the cause of death nowhere on it.

    Asserted on the row and on the lock, not on the exception: the operator's question is
    "can I run this again, and does the row say why the last one died?"."""
    from app.core.runs import LOCK_DEVICE_SWEEP, STATUS_FAILED, active_run
    from app.models.schema import Run

    connection, sweep_id, _ = collections
    boom = "jamf exploded mid-sweep"

    async def explode(*args, **kwargs):
        raise RuntimeError(boom)

    monkeypatch.setattr("app.api.collections.run_one_collection", explode)

    # The task re-raises after closing the run, and a background task's exception comes
    # back out of the ASGI transport — the 202 was already sent. What matters is below.
    with pytest.raises(RuntimeError, match=boom):
        await admin.post(f"/api/mdm/collections/{sweep_id}/run")

    await db.rollback()
    run = (
        (await db.execute(select(Run).where(Run.collection_id == sweep_id).order_by(Run.started_at.desc()).limit(1)))
        .scalars()
        .first()
    )
    assert run is not None, "the request acquired a run before it handed the task the job"
    assert run.status == STATUS_FAILED, f"the run was left {run.status}: the lock is held until the reclaim"
    assert run.error == boom, "the row carries the cause; the request log is not where an operator looks"
    assert run.finished_at is not None
    assert await active_run(db, connection.id, LOCK_DEVICE_SWEEP) is None, "the lock is free for the next run"


async def test_a_collection_deleted_under_its_job_still_closes_the_run(db, collections) -> None:
    """The other way this frame can be handed a live run and nothing to do with it.
    `Run.collection_id` is `ON DELETE SET NULL`, so the row outlives its collection while
    still holding the lock. Driven through the task rather than the endpoint: under the
    ASGI transport the background task runs inside the request, which leaves no window to
    delete anything in between."""
    from app.api.collections import _run_collection_task
    from app.core.context import Actor
    from app.core.runs import LOCK_DEVICE_SWEEP, STATUS_FAILED, TRIGGER_MANUAL, acquire, active_run
    from app.core.tenancy import OPERATIONAL_TENANT_ID
    from app.models.schema import Collection, Run

    connection, sweep_id, _ = collections
    acquisition = await acquire(db, connection, trigger=TRIGGER_MANUAL, lock_class=LOCK_DEVICE_SWEEP, collection_id=sweep_id)
    assert acquisition.started
    job_id = acquisition.run.id

    sweep = await db.get(Collection, sweep_id)
    assert sweep is not None
    await db.delete(sweep)
    await db.commit()

    await _run_collection_task(
        sweep_id,
        Actor(type="account", label=ADMIN[0], tenant_id=OPERATIONAL_TENANT_ID),
        OPERATIONAL_TENANT_ID,
        job_id,
    )

    await db.rollback()
    run = await db.get(Run, job_id)
    assert run is not None
    await db.refresh(run)
    assert run.status == STATUS_FAILED, f"the run was left {run.status}: the lock is held until the reclaim"
    assert "deleted" in (run.error or ""), f"the row should say why nothing ran, not sit blank: {run.error!r}"
    assert await active_run(db, connection.id, LOCK_DEVICE_SWEEP) is None, "the lock is free for the next run"


@pytest.mark.parametrize("kind", ["device_sweep", "recent_activity"])
async def test_a_poll_deleted_before_its_run_begins_is_not_taken_for_a_full_sweep(
    admin, db, collections, monkeypatch, kind
) -> None:
    """A full sweep that failed is a point in the fleet's history. The run says which it was: its collection cannot any more."""
    from app.api import collections as api
    from app.models.schema import Collection, PostureSnapshot, Run

    _, collection_id, _ = collections
    (await db.get(Collection, collection_id)).kind = kind
    await db.commit()
    task = api._run_collection_task

    async def after_its_deletion(*args) -> None:
        await db.execute(delete(Collection).where(Collection.id == collection_id))
        await db.commit()
        await task(*args)

    monkeypatch.setattr(api, "_run_collection_task", after_its_deletion)
    accepted = await admin.post(f"/api/mdm/collections/{collection_id}/run")
    assert accepted.status_code == 202, accepted.text
    job_id = uuidlib.UUID(accepted.json()["jobId"])
    assert "deleted" in await db.scalar(select(Run.error).where(Run.id == job_id))
    points = await db.scalar(select(func.count(PostureSnapshot.id)).where(PostureSnapshot.full_sweep_run_id == job_id))
    assert bool(points) is (kind == "device_sweep")


async def test_a_held_lock_answers_with_the_holder_and_queues_nothing(admin, db, collections) -> None:
    """No `jamf` fixture here on purpose: a second run would have to reach Jamf, and
    there is nothing for it to reach."""
    from app.core.runs import LOCK_DEVICE_SWEEP, TRIGGER_SWEEP, acquire, finish

    connection, sweep_id, _ = collections
    holder = await acquire(db, connection, trigger=TRIGGER_SWEEP, lock_class=LOCK_DEVICE_SWEEP)
    assert holder.started
    before = await _runs_on(db, connection.id)
    try:
        accepted = await admin.post(f"/api/mdm/collections/{sweep_id}/run")
        assert accepted.status_code == 202, accepted.text
        body = accepted.json()
        assert body["started"] is False and body["status"] == "running"
        assert body["jobId"] == str(holder.run.id), "the answer names the run that holds the connection"
        assert await _runs_on(db, connection.id) == before, "nothing was started or queued behind the holder"
    finally:
        assert await finish(db, holder.run, ok=True)


async def test_a_webhook_collection_is_still_refused(admin, db, collections) -> None:
    connection, _, webhook_id = collections
    before = await _runs_on(db, connection.id)
    refused = await admin.post(f"/api/mdm/collections/{webhook_id}/run")
    assert refused.status_code == 409, refused.text
    assert "event-driven" in refused.json()["detail"]
    assert await _runs_on(db, connection.id) == before


@pytest.mark.parametrize(
    ("endpoint", "worker", "lock_class"),
    [
        ("sync", "run_enabled_collections", "device_sweep"),
        ("re-emit", "re_emit_connection", "re_emit"),
    ],
)
async def test_connection_failure_rolls_back_work_closes_run_and_allows_retry(
    admin, db, collections, monkeypatch: pytest.MonkeyPatch, endpoint: str, worker: str, lock_class: str
) -> None:
    """Both connection workers must release their run after rollback (#588)."""
    from sqlalchemy import update

    from app.core.runs import STATUS_FAILED, active_run
    from app.models.schema import MdmConnection, Run

    connection, _, _ = collections
    connection_id, original_name = connection.id, connection.name
    boom = f"synthetic {endpoint} failure"

    async def explode(work_db, work_connection, **kwargs):
        # A flushed write proves finish does not accidentally commit partial work.
        await work_db.execute(update(MdmConnection).where(MdmConnection.id == work_connection.id).values(name="uncommitted work"))
        raise RuntimeError(boom)

    monkeypatch.setattr(f"app.api.connections.{worker}", explode)
    seen = set()
    for _ in range(2):
        with pytest.raises(RuntimeError, match=boom):
            await admin.post(f"/api/mdm/connections/{connection_id}/{endpoint}")
        await db.rollback()
        runs = (
            (await db.execute(select(Run).where(Run.mdm_connection_id == connection_id, Run.lock_class == lock_class)))
            .scalars()
            .all()
        )
        new_runs = [run for run in runs if run.id not in seen]
        assert len(new_runs) == 1, "retry must acquire a new run rather than join the failed one"
        run = new_runs[0]
        seen.add(run.id)
        assert run.status == STATUS_FAILED
        assert run.error == boom
        assert run.finished_at is not None
        assert await active_run(db, connection_id, lock_class) is None
        assert await db.scalar(select(MdmConnection.name).where(MdmConnection.id == connection_id)) == original_name
