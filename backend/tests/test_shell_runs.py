"""What LoonInspect.app's shell may be told without a session (#1089): the rule, from both sides.

`GET /api/shell/runs-in-progress` names the connection a collection run is in progress on, for the
update confirmation's sentence. The shell has no session; it has the token it handed this start of
the server in the environment. With that token, the runs; without it, a refusal that says nothing,
not even a count; on a container, no route at all. tests/test_shell_runs_db.py asks it about a real
held run. Mounted on a bare FastAPI app, as tests/test_health.py mounts its router.
"""

from __future__ import annotations

import asyncio
import uuid
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import shell
from app.core import runs, work_hold
from app.core.config import settings

TOKEN = "6f0d2a4e8b1c4d3e9a7f2c5b8e1d4a60" * 2


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    api = FastAPI()
    api.include_router(shell.router)
    monkeypatch.setattr(settings, "instance_kind", "mac-app")
    monkeypatch.setenv(shell.SHELL_TOKEN_VARIABLE, TOKEN)
    monkeypatch.setattr(shell, "held_collection_runs", dict)  # no run held: nothing to read from a database
    return TestClient(api)


def ask(client: TestClient, token: str | None):
    return client.get("/api/shell/runs-in-progress", headers={} if token is None else {shell.SHELL_TOKEN_HEADER: token})


def test_with_the_shells_token_the_answer_is_the_runs(client: TestClient) -> None:
    answered = ask(client, TOKEN)
    assert answered.status_code == 200
    assert answered.json() == {"runs": []}  # no run in progress: an empty list, never a refusal
    assert answered.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("token", [None, "", "x", TOKEN[:-1], TOKEN + "0", TOKEN.upper()])
def test_without_it_the_answer_says_nothing(client: TestClient, token: str | None) -> None:
    refused = ask(client, token)
    assert refused.status_code == 403
    assert refused.json() == {"detail": shell.REFUSED}  # no count, no name, no run
    assert TOKEN not in refused.text and "cache-control" not in refused.headers


def test_a_session_is_not_the_proof(client: TestClient) -> None:
    """The route is the shell's: a signed-in page reads runs from /api/runs, with its own permissions."""
    signed_in = {"Cookie": "loon_session=a-session", "Authorization": "Bearer x"}
    refused = client.get("/api/shell/runs-in-progress", headers=signed_in)
    assert refused.status_code == 403


def test_a_server_started_without_a_token_answers_no_one(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    for value in (None, ""):
        if value is None:
            monkeypatch.delenv(shell.SHELL_TOKEN_VARIABLE)
        else:
            monkeypatch.setenv(shell.SHELL_TOKEN_VARIABLE, value)
        assert ask(client, "").status_code == 403
        assert ask(client, TOKEN).status_code == 403


def test_a_container_has_no_such_route(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "instance_kind", "container")
    absent = ask(client, TOKEN)
    assert (absent.status_code, absent.json()) == (404, {"detail": "Not Found"})  # as a path nothing serves answers


def test_only_collection_runs_are_held_ones_to_ask_about(monkeypatch: pytest.MonkeyPatch) -> None:
    """A device sweep and a catalog refresh run again on their schedule, which the confirmation's sentence
    says; a webhook run, one computer's update and a re-emit are not collection runs. A run the stop has
    taken is not in progress any more, and a run with no tenant has no row to name."""
    tenant, other = uuid.uuid4(), uuid.uuid4()
    held = {
        (sweep := uuid.uuid4()): runs._Held(tenant, runs.LOCK_DEVICE_SWEEP, None),
        (catalog := uuid.uuid4()): runs._Held(other, runs.LOCK_CATALOG, None),
        uuid.uuid4(): runs._Held(tenant, runs.LOCK_WEBHOOK, None),
        uuid.uuid4(): runs._Held(tenant, runs.LOCK_DEVICE_REFRESH, None),
        uuid.uuid4(): runs._Held(tenant, runs.LOCK_RE_EMIT, None),
        uuid.uuid4(): runs._Held(None, runs.LOCK_DEVICE_SWEEP, None),
        (ending := uuid.uuid4()): runs._Held(tenant, runs.LOCK_DEVICE_SWEEP, None),
    }
    monkeypatch.setattr(runs, "_held", held)
    monkeypatch.setattr(runs, "_ending", {ending: held[ending]})
    assert runs.held_collection_runs() == {tenant: [sweep], other: [catalog]}


# --- holding new runs while a managed update waits (#1116) ---------------------------------------


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch):
    """The hold's clock, moved by hand, with no organization to read runs from. No hold outlives its test."""
    now = SimpleNamespace(seconds=1000.0)
    monkeypatch.setattr(work_hold.time, "monotonic", lambda: now.seconds)
    monkeypatch.setattr(work_hold, "_until", 0.0)

    async def none() -> list[uuid.UUID]:
        return []

    monkeypatch.setattr(shell, "operational_tenant_ids", none)
    return now


HOLD = "/api/shell/hold-new-runs"
PROOF = {shell.SHELL_TOKEN_HEADER: TOKEN}


def test_the_shell_holds_new_runs_and_ends_the_hold(client: TestClient, clock) -> None:
    answered = client.post(HOLD, headers=PROOF)
    assert (answered.status_code, answered.json()) == (200, {"runs": []})
    assert answered.headers["cache-control"] == "no-store"
    assert work_hold.held()
    released = client.delete(HOLD, headers=PROOF)
    assert (released.status_code, released.content) == (204, b"")
    assert not work_hold.held()


def test_a_hold_nobody_renews_ends_by_itself_and_says_so(client: TestClient, clock, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("INFO", logger=work_hold.logger.name)
    client.post(HOLD, headers=PROOF)
    clock.seconds += 29
    assert work_hold.held()
    client.post(HOLD, headers=PROOF)  # renewed: 30 seconds from here
    clock.seconds += 29
    assert work_hold.held()
    clock.seconds += 1
    assert not work_hold.held() and not work_hold.held()
    assert [record.message for record in caplog.records if record.name == work_hold.logger.name] == [
        "new collection runs held: LoonInspect.app has a managed update waiting",
        "new collection runs start again: LoonInspect.app stopped renewing the hold",
    ]


def test_an_answer_that_outlasts_the_hold_is_not_given(client: TestClient, clock, monkeypatch: pytest.MonkeyPatch) -> None:
    async def slowly() -> list[uuid.UUID]:
        clock.seconds += 31
        return []

    monkeypatch.setattr(shell, "operational_tenant_ids", slowly)
    answered = client.post(HOLD, headers=PROOF)
    assert (answered.status_code, answered.json()) == (503, {"detail": "The hold ran out. Ask again."})


@pytest.mark.parametrize("method", ["POST", "DELETE"])
def test_nobody_but_the_shell_holds_or_releases(client: TestClient, clock, monkeypatch: pytest.MonkeyPatch, method: str) -> None:
    if method == "DELETE":
        work_hold.hold()
    before = work_hold.held()
    signed_in = {"Cookie": "loon_session=a-session", "Authorization": "Bearer x"}
    for headers in ({}, signed_in, {shell.SHELL_TOKEN_HEADER: TOKEN[:-1]}):
        refused = client.request(method, HOLD, headers=headers)
        assert (refused.status_code, refused.json()) == (403, {"detail": shell.REFUSED})
    monkeypatch.setattr(settings, "instance_kind", "container")
    assert client.request(method, HOLD, headers=PROOF).status_code == 404
    assert work_hold.held() is before


@pytest.mark.asyncio
async def test_a_run_let_through_just_before_is_waited_for(monkeypatch: pytest.MonkeyPatch) -> None:
    """An answer that nothing runs is given only once nothing is being started."""
    with work_hold.starting():
        waiting = asyncio.create_task(work_hold.settled())
        await asyncio.sleep(0.05)
        assert not waiting.done()
    assert await waiting is True
    monkeypatch.setattr(work_hold, "SETTLE_SECONDS", 0.05)
    with pytest.raises(RuntimeError), work_hold.starting():
        assert await work_hold.settled() is False
        raise RuntimeError("the insert failed")
    assert await work_hold.settled() is True, "a start that failed is still counted"


@pytest.mark.asyncio
async def test_nothing_new_starts_under_a_hold(clock, monkeypatch: pytest.MonkeyPatch) -> None:
    from app import main
    from app.agent import worker

    in_progress = {runs.LOCK_CATALOG: object()}

    async def holder(db, connection_id, lock_class):
        return in_progress.get(lock_class)

    async def reclaim(db):
        return 0

    async def insert(*args, **kwargs):
        assert work_hold._starting == 0, "a webhook's run is not one the shell waits for"
        return "inserted"

    async def asked():
        raise AssertionError("a loop looked for work under a hold")

    for name, stand_in in (("active_run", holder), ("_reclaim_stale", reclaim), ("_insert", insert)):
        monkeypatch.setattr(runs, name, stand_in)
    monkeypatch.setattr(worker, "operational_tenant_ids", asked)
    monkeypatch.setattr(main, "operational_tenant_ids", asked)
    connection = SimpleNamespace(id=7)
    work_hold.hold()
    for lock_class in (runs.LOCK_DEVICE_SWEEP, runs.LOCK_RE_EMIT, runs.LOCK_DEVICE_REFRESH):
        with pytest.raises(runs.NewRunsHeld) as refused:
            await runs.acquire(None, connection, trigger=runs.TRIGGER_MANUAL, lock_class=lock_class)
        assert str(refused.value).startswith("Nothing was started: your organization has an update for LoonInspect")
    # Run now during a run joins it, which starts nothing new.
    joined = await runs.acquire(None, connection, trigger=runs.TRIGGER_MANUAL, lock_class=runs.LOCK_CATALOG)
    assert (joined.run, joined.started) == (in_progress[runs.LOCK_CATALOG], False)
    assert await runs.acquire(None, connection, trigger=runs.TRIGGER_WEBHOOK, lock_class=runs.LOCK_WEBHOOK) == "inserted"
    assert await worker.tick(None) is False
    await main.collections_tick()
