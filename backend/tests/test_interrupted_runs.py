"""A run this process holds ends as interrupted when it stops (#1089): the parts that need no database.

The sentences, each true of the instance that writes it; the server's order, which ends the runs before uvicorn
drains the requests holding them; and the stop's cancellation, which ends the task holding a run quietly and leaves
anybody else's cancellation to escape. The row, its log and the next acquisition are `test_interrupted_runs_db.py`.
"""

from __future__ import annotations

import asyncio
import gc
import logging
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
import uvicorn

from app import serve
from app.core import runs
from app.core.config import settings


@pytest.fixture(autouse=True)
def lifted(monkeypatch: pytest.MonkeyPatch) -> None:
    """Whatever a test did, the process accepts runs again after it, as after the application's own shutdown."""
    monkeypatch.setattr(runs, "_stopping", False)
    monkeypatch.setattr(runs, "_ending", {})


def test_the_mac_app_says_the_issues_sentence_and_the_container_its_own(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "instance_kind", "mac-app")
    assert runs.interrupted_error(runs.LOCK_DEVICE_SWEEP) == (
        "interrupted: LoonInspect quit while this run was waiting on Jamf; it runs again on its schedule"
    )
    monkeypatch.setattr(settings, "instance_kind", "container")
    assert runs.interrupted_error(runs.LOCK_CATALOG) == (
        "interrupted: the LoonInspect container stopped while this run was waiting on Jamf; it runs again on its schedule"
    )


@pytest.mark.parametrize(
    ("lock_class", "ending"),
    [
        (runs.LOCK_WEBHOOK, "while this run was waiting on Jamf; the next sweep reads this computer again"),
        (runs.LOCK_DEVICE_REFRESH, "while this run was waiting on Jamf; the next sweep reads this computer again"),
        (runs.LOCK_RE_EMIT, "while this re-emit was in progress; start it again from Settings › Connections"),
    ],
)
def test_a_run_with_no_schedule_of_its_own_says_what_happens_instead(
    monkeypatch: pytest.MonkeyPatch, lock_class: str, ending: str
) -> None:
    """A webhook and a device update read one computer, and a re-emit asks Jamf nothing and has no schedule:
    "it runs again on its schedule" would be false of all three."""
    monkeypatch.setattr(settings, "instance_kind", "mac-app")
    assert runs.interrupted_error(lock_class) == f"interrupted: LoonInspect quit {ending}"


def test_a_reclaim_on_the_mac_app_names_its_log_and_no_container(monkeypatch: pytest.MonkeyPatch) -> None:
    stale = f"reclaimed: no heartbeat within {settings.run_stale_after_seconds}s — progress was not observed."
    monkeypatch.setattr(settings, "instance_kind", "mac-app")
    assert runs.reclaim_error() == (
        f"{stale} LoonInspect stopped without closing the run, or this Mac slept while it ran; "
        "shell.log and backend.log (LoonInspect › Show Logs in Finder) say which."
    )
    monkeypatch.setattr(settings, "instance_kind", "container")
    assert runs.reclaim_error() == f"{stale} Check the container log and database connectivity before retrying the run."


async def test_the_server_ends_the_runs_it_holds_before_uvicorn_drains(monkeypatch: pytest.MonkeyPatch) -> None:
    """uvicorn's drain waits on every request, a Sync now's background sweep included; ended after it, a sweep
    waiting on Jamf would still hold the process until the Mac shell's kill."""
    order: list[str] = []

    async def stop() -> int:
        order.append("runs")
        return 0

    async def drain(self, sockets=None) -> None:
        order.append("uvicorn")

    monkeypatch.setattr(runs, "stop_held_runs", stop)
    monkeypatch.setattr(uvicorn.Server, "shutdown", drain)
    await serve.Server(uvicorn.Config("app.main:app")).shutdown()
    assert order == ["runs", "uvicorn"]


async def test_a_stop_that_fails_still_lets_the_server_shut_down(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    drained: list[bool] = []

    async def stop() -> int:
        raise RuntimeError("the database went first")

    async def drain(self, sockets=None) -> None:
        drained.append(True)

    monkeypatch.setattr(runs, "stop_held_runs", stop)
    monkeypatch.setattr(uvicorn.Server, "shutdown", drain)
    caplog.set_level(logging.ERROR, logger="app.serve")
    await serve.Server(uvicorn.Config("app.main:app")).shutdown()
    assert drained == [True]
    assert [record.getMessage() for record in caplog.records] == [
        "stopping: the runs this process holds could not all be ended; shutting down regardless. A run left running "
        "is closed as failed by the next run to start once its heartbeat is RUN_STALE_AFTER_SECONDS old. The traceback "
        "below names the cause; check database connectivity first (docs/troubleshooting.md §1 step 7)"
    ]


def _run() -> SimpleNamespace:
    """A run as `entered` reads one. No tenant, so the stop has no row to close and needs no database."""
    return SimpleNamespace(
        id=uuid.uuid4(),
        tenant_id=None,
        mdm_connection_id=1,
        collection_id=None,
        trigger=runs.TRIGGER_MANUAL,
        comparison=runs.COMPARISON_DELTA,
        lock_class=runs.LOCK_DEVICE_SWEEP,
        window_start=datetime.now(UTC),
    )


async def test_the_stop_ends_a_task_waiting_inside_a_run_and_the_task_reports_nothing() -> None:
    reached = asyncio.Event()

    @runs.ends_at_stop
    async def sweep() -> None:
        async with runs.entered(_run()):
            reached.set()
            await asyncio.Event().wait()  # Jamf, holding the inventory page

    sweeping = asyncio.create_task(sweep())
    await reached.wait()
    await runs.stop_held_runs()
    assert sweeping.done() and not sweeping.cancelled() and sweeping.exception() is None
    assert runs._held == {}


async def test_a_task_that_outlasts_the_stops_wait_is_named_with_the_next_check(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Its run is closed regardless; the line says which runs, where to read what each was doing, and when it
    is worth a report (docs/diagnosability.md rule 2)."""
    reached, release = asyncio.Event(), asyncio.Event()
    run = _run()

    async def stubborn() -> None:
        async with runs.entered(run):
            reached.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                await release.wait()  # a frame that does not let go when it is cancelled

    holding = asyncio.create_task(stubborn())
    await reached.wait()
    monkeypatch.setattr(runs, "_STOP_SETTLE_SECONDS", 0.05)
    caplog.set_level(logging.WARNING, logger="app.core.runs")
    await runs.stop_held_runs()
    release.set()
    await asyncio.wait({holding}, timeout=5)
    [record] = [r for r in caplog.records if "did not end within" in r.getMessage()]
    assert record.getMessage() == (
        "stopping: 1 task(s) holding a run did not end within 0s of being cancelled; their runs are closed as "
        "interrupted regardless. Each run's log (GET /api/runs/<jobId>/log) says what it was doing last. If the "
        "process then had to be killed (shell.log: 'the backend did not stop within 15 s'; a container's exit code "
        "137), report it with these run ids"
    )
    assert record.run_ids == [str(run.id)]


async def test_a_cancellation_that_is_not_the_stops_still_escapes() -> None:
    reached = asyncio.Event()

    @runs.ends_at_stop
    async def sweep() -> None:
        async with runs.entered(_run()):
            reached.set()
            await asyncio.Event().wait()

    sweeping = asyncio.create_task(sweep())
    await reached.wait()
    sweeping.cancel()
    with pytest.raises(asyncio.CancelledError):
        await sweeping


@pytest.mark.parametrize("another", ["none", "before the stop's", "between its two", "after both"])
async def test_a_task_cancelled_twice_by_the_stop_reports_only_another_cancellation(
    monkeypatch: pytest.MonkeyPatch, another: str
) -> None:
    """The process stops twice, and a task that outlasts the first call's wait is cancelled by both."""
    reached, release = asyncio.Event(), asyncio.Event()

    @runs.ends_at_stop
    async def stubborn() -> None:
        async with runs.entered(_run()):
            reached.set()
            await runs._whole(release.wait())  # as the commit that starts a run is waited for

    holding = asyncio.create_task(stubborn())
    await reached.wait()
    monkeypatch.setattr(runs, "_STOP_SETTLE_SECONDS", 0.05)
    for now in ("before the stop's", "between its two", "after both"):
        if another == now:
            holding.cancel()
            await asyncio.sleep(0)
        if now != "after both":
            await runs.stop_held_runs()
    release.set()
    await asyncio.wait({holding}, timeout=5)
    assert holding.done() and holding.cancelled() is (another != "none")


async def test_only_what_the_schedulers_shutdown_cancels_is_counted_as_the_stops(monkeypatch: pytest.MonkeyPatch) -> None:
    """Three tasks outlast the stop. It cancels one, and somebody else the others, just before it and after."""
    release = {name: asyncio.Event() for name in ("cancelled", "before", "after")}

    @runs.ends_at_stop
    async def starting(name: str) -> None:
        async with runs.entered(_run()):
            await runs._whole(release[name].wait())

    tasks = {name: asyncio.create_task(starting(name)) for name in release}
    await asyncio.sleep(0.01)
    monkeypatch.setattr(runs, "_STOP_SETTLE_SECONDS", 0.05)
    await runs.stop_held_runs()
    loop = asyncio.get_running_loop()
    loop.call_soon(tasks["before"].cancel)
    await runs.cancel_for_stop(lambda: loop.call_soon(tasks["cancelled"].cancel))
    tasks["after"].cancel()
    for event in release.values():
        event.set()
    await asyncio.wait(tasks.values(), timeout=5)
    assert {name for name, task in tasks.items() if task.cancelled()} == {"before", "after"}
    assert all(task.done() for task in tasks.values())


@pytest.mark.parametrize("stops", [1, 2])
async def test_a_timeout_that_runs_out_as_the_stop_comes_is_not_another_cancellation(
    monkeypatch: pytest.MonkeyPatch, stops: int
) -> None:
    limits: list[asyncio.Timeout] = []

    @runs.ends_at_stop
    async def reading() -> None:
        async with runs.entered(_run()), asyncio.timeout(60) as limit:
            limits.append(limit)
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                if stops == 2:
                    await asyncio.Event().wait()
                raise

    holding = asyncio.create_task(reading())
    await asyncio.sleep(0.01)
    monkeypatch.setattr(runs, "_STOP_SETTLE_SECONDS", 0.05)
    limits[0].reschedule(asyncio.get_running_loop().time())
    await asyncio.sleep(0)
    assert holding.cancelling() == 1, "the timeout's, and the task has yet to hear of it"
    for _ in range(stops):
        assert not holding.done()
        await runs.stop_held_runs()
    assert holding.done() and not holding.cancelled() and holding.exception() is None


async def test_a_commit_that_fails_after_the_stop_cancelled_its_task_is_said_once(caplog: pytest.LogCaptureFixture) -> None:
    """By this line, and not by asyncio's "exception was never retrieved", which names nothing to check."""
    reached, answer = asyncio.Event(), asyncio.Event()

    async def commit() -> None:
        reached.set()
        await answer.wait()
        raise ConnectionError("the database went first")

    starting = asyncio.create_task(runs._whole(commit()))
    await reached.wait()
    starting.cancel()
    await asyncio.sleep(0)
    answer.set()
    with pytest.raises(asyncio.CancelledError):
        await starting
    gc.collect()
    [record] = caplog.records
    assert record.getMessage().startswith("stopping: the commit that starts a run failed.") and record.exc_info


async def test_a_run_entered_while_the_process_stops_ends_before_its_work() -> None:
    """A Sync now the server answered a moment before it was told to stop enters its run afterwards; it must not
    start a sweep the drain would then wait on."""
    worked: list[bool] = []
    await runs.stop_held_runs()

    @runs.ends_at_stop
    async def sweep() -> None:
        async with runs.entered(_run()):
            await asyncio.sleep(0)
            worked.append(True)

    entering = asyncio.create_task(sweep())
    await asyncio.wait_for(entering, 5)
    assert worked == [] and entering.exception() is None
