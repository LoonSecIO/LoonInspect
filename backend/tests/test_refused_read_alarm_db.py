# ruff: noqa: F811 — imported pytest fixtures are injected by name.
"""A read of computers that Jamf Pro refuses raises one `run.failed` a day for the connection, whichever run asked.

A missing Read Computers lasts until somebody edits the API Role, and every sweep, every webhook and every press of a button
meets it again. Each names what it was reading (#1378), and the daily limit finds an earlier alarm by its text, so each
lists the others' sentences. Every refusal is still a failed run with its reason.

Gated on RUN_DB_TESTS like the other database-backed suites.
"""

from __future__ import annotations

import asyncio
import os

import pytest
from sqlalchemy import select

from app.core.config import settings
from tests.test_jamf_sign_in_db import _webhook
from tests.test_mdm_base_url_at_run_db import _alarms, _collect, _refused_runs, lab  # noqa: F401
from tests.test_tenant_switch_db import accounts, admin  # noqa: F401

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]


class Runs:
    """The four ways a computer is read, on one connection."""

    def __init__(self, admin, db, jamf, lab) -> None:
        self.admin, self.db, self.jamf, self.lab = admin, db, jamf, lab

    def answers(self, status: int) -> None:
        self.jamf.transient = [("/computers-inventory", status, {})] * 99

    async def make(self, how: str) -> None:
        if how == "a sweep":
            await _collect(self.db, self.lab.id, "device_sweep")
        elif how == "a webhook":
            assert (await _webhook(self.db, self.lab.id, self.jamf.real["id"])).status_code == 502
        elif how == "sync now":
            assert (await self.admin.post(f"{self.lab.url}/sync")).status_code == 202
        else:
            assert (await self.admin.post(f"/api/devices/{self.lab.device_id}/refresh")).status_code == 502


@pytest.fixture
def runs(admin, db, jamf, lab, monkeypatch) -> Runs:
    monkeypatch.setattr(settings, "allow_insecure_mdm_base_url", True)  # the lab's address is http, and is not what fails here
    return Runs(admin, db, jamf, lab)


HOW = ["a sweep", "a webhook", "update this device", "sync now"]


@pytest.mark.parametrize("status", [401, 403])
@pytest.mark.parametrize("first", HOW)
async def test_a_refused_read_raises_one_alarm_a_day(runs, first: str, status: int) -> None:
    from app.models.schema import EventOutbox

    runs.answers(status)
    await runs.make(first)
    (reason,) = await _refused_runs(runs.db, runs.lab.id)
    sent = select(EventOutbox.payload["error"].astext).where(
        EventOutbox.event_type == "run.failed", EventOutbox.payload["connectionID"].astext == str(runs.lab.id)
    )
    assert set(await runs.db.scalars(sent)) == {reason}, "the first is sent, whichever it is, in its own run's words"
    for _ in range(2):
        for how in HOW:
            await runs.make(how)
    said = await _refused_runs(runs.db, runs.lab.id)
    assert len(said) == 9 and all("Jamf Pro refused to read " in one and f"({status})" in one for one in said)
    assert len(set(said)) == 3, "each kind of run names its own read, and Sync now is a sweep"
    assert await _alarms(runs.db, runs.lab.id) == 1


async def test_another_refusal_the_same_day_is_its_own_alarm(runs) -> None:
    """The privilege added, and then a proxy in the way: two things to fix."""
    for status, alarms in ((403, 1), (401, 2)):
        runs.answers(status)
        for how in HOW:
            await runs.make(how)
        assert await _alarms(runs.db, runs.lab.id) == alarms


async def test_an_answer_that_refuses_nothing_keeps_its_alarm_every_time(runs) -> None:
    runs.answers(400)
    for how in ("a sweep", "a sweep", "a webhook", "a webhook"):
        await runs.make(how)
    assert await _alarms(runs.db, runs.lab.id) == 4


@pytest.mark.parametrize("at_once", [2, 6])
async def test_refusals_that_arrive_together_raise_one_alarm_between_them(runs, monkeypatch, at_once: int) -> None:
    """Each run is closed as failed before it asks whether the day's alarm was raised, so runs that close together all see
    each other. Held here until every one has closed: one must speak, and only one."""
    from app.core import runs as runs_module
    from app.core.database import session_for_tenant
    from app.models.schema import MdmConnection

    asks, everyone = runs_module._already_alarmed_today, asyncio.Barrier(at_once)

    async def once_all_have_closed(*args, **kwargs):
        await everyone.wait()
        return await asks(*args, **kwargs)

    tenant_id = (await runs.db.get(MdmConnection, runs.lab.id)).tenant_id

    async def webhook() -> int:
        async with session_for_tenant(tenant_id) as own:  # each request has a session of its own, as in production
            return (await _webhook(own, runs.lab.id, runs.jamf.real["id"])).status_code

    monkeypatch.setattr(runs_module, "_already_alarmed_today", once_all_have_closed)
    runs.answers(403)
    assert await asyncio.gather(*(webhook() for _ in range(at_once))) == [502] * at_once
    assert len(await _refused_runs(runs.db, runs.lab.id)) == at_once
    assert await _alarms(runs.db, runs.lab.id) == 1


async def test_an_alarm_that_was_lost_does_not_silence_the_day(runs, monkeypatch) -> None:
    """The outbox could not take the first one. The next refusal says it, instead of pointing at a run nobody heard of."""
    from app.core import runs as runs_module

    async def full_disk(*_args, **_kwargs) -> None:
        raise RuntimeError("no room")

    runs.answers(403)
    with monkeypatch.context() as patch:
        patch.setattr(runs_module, "_enqueue_run_failed", full_disk)
        await runs.make("a sweep")
    assert await _alarms(runs.db, runs.lab.id) == 0
    for _ in range(2):
        await runs.make("a sweep")
    assert await _alarms(runs.db, runs.lab.id) == 1
