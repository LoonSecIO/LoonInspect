"""One tenant's failure does not end a scheduled tick for the tenants behind it (#466).

Six scheduled loops in `app.main` iterate every operational tenant. Three of them always
guarded the per-tenant body; the outbox tick and the two nightly purges did not, so the
first tenant whose work raised ended the pass for every tenant sorted after it — the
outbox tick indefinitely, every thirty seconds, with nothing in the container log naming
a tenant and `GET /api/destinations` reporting a rising `pendingCount` and
`lastError: null` for tenants nothing had been attempted for.

Pinned here in the pure lane on purpose: the tenant list and the per-tenant session are
stubbed, so what each test exercises is the loop's control flow and the words it logs,
which is the whole of the change. The tenancy of these jobs — that each tenant's work
happens in a session scoped to it — is `test_tenancy_sweep.py`'s subject and is not
restated here.
"""

from __future__ import annotations

import logging
import uuid as uuidlib
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any

import pytest

from app import main

# Sorted by slug in the real loop; here simply first and second.
TENANT_A = uuidlib.UUID("00000000-0000-0000-0000-0000000004a6")
TENANT_B = uuidlib.UUID("00000000-0000-0000-0000-0000000004b6")
CLEARED = "cleared the URL, text and contact of submission cases closed over 90 days ago or expired"


@pytest.fixture
def two_tenants(monkeypatch: pytest.MonkeyPatch) -> None:
    """Two operational tenants, a per-tenant job that reaches no database, and the
    outbox tick's lock granted.

    The stub yields the tenant id where the real one yields an `AsyncSession`, so the
    collaborators below can tell whose pass they are in from the argument they are given.
    """

    async def tenant_ids() -> list[uuidlib.UUID]:
        return [TENANT_A, TENANT_B]

    @asynccontextmanager
    async def tenant_job(tenant_id: uuidlib.UUID) -> AsyncIterator[uuidlib.UUID]:
        yield tenant_id

    @asynccontextmanager
    async def outbox_tick_lock(tenant_id: uuidlib.UUID) -> AsyncIterator[bool]:
        # Granted, always. #467's per-tenant advisory lock is a real connection to a real
        # Postgres, and what this file pins is the loop's control flow once the tick is
        # this process's to run; the refusal path is `test_outbox_tick_lock_db.py`.
        yield True

    async def no_agent_runs(db: uuidlib.UUID) -> int:
        # The nightly cleanup's agent run and standing order steps (#1169) read the database; here they find
        # nothing to end or purge.
        return 0

    monkeypatch.setattr(main, "operational_tenant_ids", tenant_ids)
    monkeypatch.setattr(main, "tenant_job", tenant_job)
    monkeypatch.setattr(main, "outbox_tick_lock", outbox_tick_lock)
    monkeypatch.setattr(main.agent_runs, "settle", no_agent_runs)
    monkeypatch.setattr(main.agent_runs, "purge", no_agent_runs)
    monkeypatch.setattr(main.agent_orders, "purge", no_agent_runs)


def _dies_for_a(seen: list[uuidlib.UUID], result: int = 0) -> Callable[..., Any]:
    """A collaborator that records whose pass called it and raises in tenant A's."""

    async def collaborator(db: uuidlib.UUID, *args: Any) -> int:
        seen.append(db)
        if db == TENANT_A:
            raise RuntimeError("this tenant's row is unusable")
        return result

    return collaborator


def _counts(seen: list[uuidlib.UUID], result: int = 0) -> Callable[..., Any]:
    """A collaborator that records whose pass called it and never raises."""

    async def collaborator(db: uuidlib.UUID, *args: Any) -> int:
        seen.append(db)
        return result

    return collaborator


def _failure(caplog: pytest.LogCaptureFixture) -> logging.LogRecord:
    """The one ERROR the tick logged, asserted to be about tenant A and to keep its
    traceback — `logger.exception`, not a swallowed exception."""
    [record] = [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert record.tenant_id == str(TENANT_A)
    assert record.exc_info is not None
    return record


async def test_the_outbox_tick_delivers_for_the_next_tenant(
    two_tenants: None, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    fanned: list[uuidlib.UUID] = []
    delivered: list[uuidlib.UUID] = []
    monkeypatch.setattr(main, "fan_out_pending", _dies_for_a(fanned))
    monkeypatch.setattr(main, "deliver_pending", _dies_for_a(delivered))

    with caplog.at_level(logging.ERROR, logger="app.main"):
        await main.outbox_worker_tick()

    assert fanned == [TENANT_A, TENANT_B]
    assert delivered == [TENANT_B]  # A never got past its fan-out
    message = _failure(caplog).getMessage()
    assert message.startswith("outbox tick failed for this tenant")
    assert "Destinations page" in message  # the next check, in the operator's words


async def test_the_outbox_cleanup_purges_for_the_next_tenant(
    two_tenants: None, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    purged: list[uuidlib.UUID] = []
    monkeypatch.setattr(main, "purge_delivered_events", _dies_for_a(purged, result=3))

    with caplog.at_level(logging.INFO, logger="app.main"):
        await main.outbox_cleanup()

    assert purged == [TENANT_A, TENANT_B]
    assert _failure(caplog).getMessage().startswith("outbox cleanup failed for this tenant")
    # And tenant B's pass still reported what it removed, rather than A's count.
    [done] = [r for r in caplog.records if r.getMessage() == "purged old outbox events"]
    assert (done.tenant_id, done.count) == (str(TENANT_B), 3)


async def test_the_run_cleanup_purges_for_the_next_tenant(
    two_tenants: None, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    runs: list[uuidlib.UUID] = []
    alerts: list[uuidlib.UUID] = []
    cases: list[uuidlib.UUID] = []
    monkeypatch.setattr(main, "purge_runs", _dies_for_a(runs, result=2))
    monkeypatch.setattr(main, "purge_closed_alerts", _dies_for_a(alerts, result=1))
    monkeypatch.setattr(main, "forget_closed", _counts(cases))

    with caplog.at_level(logging.INFO, logger="app.main"):
        await main.run_cleanup()

    assert runs == [TENANT_A, TENANT_B]
    assert alerts == [TENANT_B]  # A never got past its runs
    assert cases == [TENANT_A, TENANT_B]  # a step of its own: A's failed purge skips none of it
    assert _failure(caplog).getMessage().startswith("run cleanup failed for this tenant")
    assert [r.getMessage() for r in caplog.records if r.levelno == logging.INFO] == [
        CLEARED,
        CLEARED,  # one line a night per tenant, a zero included
        "purged old runs",
        "purged closed alerts",
    ]


async def test_the_submission_clock_clears_for_the_next_tenant(
    two_tenants: None, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    cases: list[uuidlib.UUID] = []
    runs: list[uuidlib.UUID] = []
    monkeypatch.setattr(main, "forget_closed", _dies_for_a(cases, result=3))
    monkeypatch.setattr(main, "purge_runs", _counts(runs))
    monkeypatch.setattr(main, "purge_closed_alerts", _counts([]))

    with caplog.at_level(logging.INFO, logger="app.main"):
        await main.run_cleanup()

    assert cases == [TENANT_A, TENANT_B]
    assert runs == [TENANT_A, TENANT_B]  # A's runs are purged all the same
    assert _failure(caplog).getMessage().startswith("submission cleanup failed for this tenant")
    [done] = [r for r in caplog.records if r.getMessage() == CLEARED]
    assert (done.tenant_id, done.count) == (str(TENANT_B), 3)


async def test_the_change_log_purge_is_a_step_of_its_own(
    two_tenants: None, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """#785: with its clock set, the change-log purge runs per tenant before the run purge, a
    failure in it names the next check in the operator's words, and the run and alert purges
    still run for the tenant it failed in."""
    changes: list[uuidlib.UUID] = []
    runs: list[uuidlib.UUID] = []
    monkeypatch.setattr(main.settings, "change_log_retention_days", 90)
    monkeypatch.setattr(main, "purge_changes", _dies_for_a(changes, result=4))
    monkeypatch.setattr(main, "purge_runs", _counts(runs))
    monkeypatch.setattr(main, "purge_closed_alerts", _counts([]))
    monkeypatch.setattr(main, "forget_closed", _counts([]))

    with caplog.at_level(logging.INFO, logger="app.main"):
        await main.run_cleanup()

    assert changes == [TENANT_A, TENANT_B]
    assert runs == [TENANT_A, TENANT_B]  # A's runs are purged all the same
    message = _failure(caplog).getMessage()
    assert message.startswith("change-log purge failed for this tenant")
    assert "CHANGE_LOG_RETENTION_DAYS" in message  # the next check, in the operator's words
    [done] = [r for r in caplog.records if r.getMessage() == "purged old change-log rows"]
    assert (done.tenant_id, done.count, done.retention_days) == (str(TENANT_B), 4, 90)


async def test_the_agent_run_step_is_a_step_of_its_own(
    two_tenants: None, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """#1169: the agent's run records are ended and purged per tenant, a failure in the step names the
    next check in the operator's words, and the run and alert purges still run for the tenant it failed in."""
    settled: list[uuidlib.UUID] = []
    purged: list[uuidlib.UUID] = []
    runs: list[uuidlib.UUID] = []
    monkeypatch.setattr(main.agent_runs, "settle", _counts(settled, result=1))
    monkeypatch.setattr(main.agent_runs, "purge", _dies_for_a(purged, result=5))
    monkeypatch.setattr(main, "purge_runs", _counts(runs))
    monkeypatch.setattr(main, "purge_closed_alerts", _counts([]))
    monkeypatch.setattr(main, "forget_closed", _counts([]))

    with caplog.at_level(logging.INFO, logger="app.main"):
        await main.run_cleanup()

    assert settled == [TENANT_A, TENANT_B]
    assert purged == [TENANT_A, TENANT_B]
    assert runs == [TENANT_A, TENANT_B]  # A's runs are purged all the same
    message = _failure(caplog).getMessage()
    assert message.startswith("agent run cleanup failed for this tenant")
    assert "docker compose ps db" in message  # the next check, in the operator's words
    [done] = [r for r in caplog.records if r.getMessage() == "tidied agent run records"]
    assert (done.tenant_id, done.interrupted, done.count) == (str(TENANT_B), 1, 5)
    assert done.retention_days == main.agent_runs.RETENTION_DAYS


async def test_the_change_log_purge_is_skipped_while_its_clock_is_off(
    two_tenants: None, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The default: 0 means the change log is kept for ever, and the night never calls the purge."""
    changes: list[uuidlib.UUID] = []
    monkeypatch.setattr(main.settings, "change_log_retention_days", 0)
    monkeypatch.setattr(main, "purge_changes", _counts(changes, result=99))
    monkeypatch.setattr(main, "purge_runs", _counts([]))
    monkeypatch.setattr(main, "purge_closed_alerts", _counts([]))
    monkeypatch.setattr(main, "forget_closed", _counts([]))

    with caplog.at_level(logging.INFO, logger="app.main"):
        await main.run_cleanup()

    assert changes == []
    assert not [r for r in caplog.records if "change-log" in r.getMessage()]
