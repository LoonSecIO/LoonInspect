"""What a person's question leaves behind on Postgres (#1169), and what ends it: no record changed,
nothing in the outbox, no token, and a run that ends with the session that asked and goes on without
its start record.

Each run is asked for, polled and read through the routes, by a person signed in. Only the model
server is a stand-in. Gated on RUN_DB_TESTS.
"""

# ruff: noqa: F811 — imported fixtures are injected by pytest.
from __future__ import annotations

import errno
import logging
import os
from datetime import UTC, datetime

import pytest
import pytest_asyncio
from sqlalchemy import delete, func, select

from app.agent import runs as agent_runs
from app.agent.bridge import AGENT_TOOLS
from app.core import audit, outbox, run_grant
from app.core.config import settings
from app.core.database import session_for_tenant
from app.core.feature_flags import AGENT_FLAG
from app.models.schema import AccountTenant, ApiToken, ApiTokenTenant, Base, Destination, EventOutbox, OutboxDelivery
from tests.agent import seed
from tests.agent.test_agent_bridge_db import made_up  # noqa: F401
from tests.agent.test_agent_route_db import (
    CONNECTION,
    OPERATIONAL_TENANT_ID,
    PROVIDER,
    Server,
    _ask,
    _card,
    _ended,
    _nothing_held,
    _records,
    _stands_in,
    _switch,
    _until,
    answers,
    ready,  # noqa: F401
    signed_in,
)
from tests.agent.test_agent_run import answer, asks, says
from tests.test_run_grant_db import minted, people  # noqa: F401

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]

# The tables a run is meant to write: its own row, its use of the model in AI Activity's four, and what left.
ITS_OWN = {"agent_runs", "ai_usage_attempts", "ai_usage_coverage", "ai_usage_daily", "ai_usage_work", "share_log"}
# The browser that polls slides its own session once a minute. tests/test_run_grant_db.py holds that a
# run's reads do not.
THE_BROWSERS = {("sessions", "last_seen_at"), ("sessions", "expires_at")}


@pytest_asyncio.fixture(loop_scope="session")
async def over_the_fleet(made_up, people):
    """The asker as an administrator of the made-up fleet's organization too, which has the agent's
    switch and a card for as long as the test lasts. The runs' own rows go with the fleet."""
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        db.add(AccountTenant(account_id=people.asker_id, tenant_id=seed.TENANT_ID, roles=["admin"]))
        await db.commit()
    await _switch(AGENT_FLAG, True, seed.TENANT_ID)
    await _card(tenant_id=seed.TENANT_ID)
    try:
        yield people
    finally:
        await agent_runs.stop_all()
        left = dict(agent_runs._held), dict(run_grant._live)
        agent_runs._held.clear()
        run_grant._live.clear()
        await _switch(AGENT_FLAG, False, seed.TENANT_ID)
        await _card(None, tenant_id=seed.TENANT_ID)
        assert left == ({}, {}), "the test left a run or a grant held"


async def _every_row() -> dict[str, set[str]]:
    """Every row of every table: the fleet's organization's, the ones all organizations share, and
    those of the asker's own organization, where the account and its session are."""
    held: dict[str, set[str]] = {}
    for tenant_id in (seed.TENANT_ID, OPERATIONAL_TENANT_ID):
        async with session_for_tenant(tenant_id) as db:
            for table in Base.metadata.sorted_tables:
                columns = [column for column in table.c if (table.name, column.name) not in THE_BROWSERS]
                held.setdefault(table.name, set()).update(map(repr, (await db.execute(select(*columns))).all()))
    return held


async def test_a_run_changes_no_record_but_its_own_whichever_tool_it_reads_with(made_up, over_the_fleet, monkeypatch) -> None:
    """Each of the 22 tools, over a fleet with something for each to read. They are asked for six at a
    time: more results than that would meet the run's token limit."""
    tools = sorted(AGENT_TOOLS)
    names = {"X-Expected-Tenant-ID": str(seed.TENANT_ID)}
    async with signed_in(over_the_fleet.asker) as browser:
        switched = await browser.post("/api/auth/switch-tenant", json={"tenantId": str(seed.TENANT_ID)})
        assert switched.status_code == 200, switched.text
        browser.headers["X-CSRF-Token"] = browser.cookies.get("loon_csrf", "")
        before = await _every_row()
        read = []
        for first in range(0, len(tools), 6):
            calls = [(name, made_up.arguments.get(name, {})) for name in tools[first : first + 6]]
            _stands_in(monkeypatch, Server(asks(*calls), says(answer())))
            started = await _ask(browser, "What is in this fleet?", names)
            assert started.status_code == 202, started.text
            done = await _ended(browser, started.json()["id"], within=60)
            assert done["outcome"] == "no_answer", (done["outcome"], done["trail"])
            read += [entry["tool"] for entry in done["trail"] if entry["ok"]]
        after = await _every_row()
    assert read == tools, "each tool read something, so each had its chance to write"
    empty = [name for name in ("devices", "observation_spans", "device_changes", "runs", "sessions") if not before[name]]
    assert empty == [], "and there were records to change"
    changed = {name for name in before if before[name] != after[name]}
    assert changed == ITS_OWN, {name: before[name] ^ after[name] for name in changed - ITS_OWN}


@pytest.mark.parametrize(("status", "outcome"), [(200, "answered"), (500, "model_error")])
async def test_a_question_puts_nothing_in_the_outbox(ready, monkeypatch, status, outcome) -> None:
    """However it ends, with a destination that takes every event waiting for one."""
    since = datetime.now(UTC)
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        destination = Destination(
            name="leaves nothing test", type="generic_webhook", url="https://siem.example/events", enabled=True
        )
        db.add(destination)
        await db.commit()
        destination_id = destination.id
    try:
        _stands_in(monkeypatch, Server(asks(("list_connections", {})), says(answer(PROVIDER)), status=status))
        async with signed_in(ready.asker) as browser:
            done = await _ended(browser, (await _ask(browser)).json()["id"])
        assert done["outcome"] == outcome
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
            await outbox.fan_out_pending(db)  # what would put an event in the destination's queue
            await db.commit()
            events = await db.scalar(select(func.count()).select_from(EventOutbox).where(EventOutbox.created_at >= since))
            queued = select(func.count()).select_from(OutboxDelivery).join(EventOutbox)
            queued = await db.scalar(
                queued.where(OutboxDelivery.destination_id == destination_id, EventOutbox.created_at >= since)
            )
        assert (events, queued) == (0, 0)
    finally:
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
            await db.execute(delete(OutboxDelivery).where(OutboxDelivery.destination_id == destination_id))
            await db.execute(delete(Destination).where(Destination.id == destination_id))
            await db.commit()


async def _token_rows() -> list[str]:
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        return [repr(row) for model in (ApiToken, ApiTokenTenant) for row in await db.execute(select(*model.__table__.c))]


async def test_a_run_makes_no_token_while_it_reads_or_after(ready, monkeypatch) -> None:
    """Nor does it use one its person has: a token's last use is in the rows compared."""
    await minted(ready.asker_id, ["mcp:connect", "connection:read"], name="leaves nothing test")
    server = _stands_in(monkeypatch, Server(asks(("list_connections", {})), says(answer(PROVIDER)), hold=True, free=1))
    async with signed_in(ready.asker) as browser:
        before = await _token_rows()
        assert len(before) >= 2, "the person's own token, and the row that says which organization it acts in"
        run_id = (await _ask(browser)).json()["id"]
        await _until(server.reached.is_set)  # it has read the list of connections and waits for the model
        during = await _token_rows()
        server.go.set()
        done = await _ended(browser, run_id)
    assert done["outcome"] == "answered" and [entry["ok"] for entry in done["trail"]] == [True]
    assert during == before and await _token_rows() == before


async def test_signing_out_while_the_model_thinks_ends_the_run_at_its_next_read(ready, monkeypatch) -> None:
    server = _stands_in(monkeypatch, Server(asks(("list_connections", {})), says(answer(PROVIDER)), hold=True))
    async with signed_in(ready.asker) as asked, signed_in(ready.asker) as elsewhere:
        run_id = (await _ask(asked)).json()["id"]
        await _until(server.reached.is_set)
        assert (await asked.post("/api/auth/logout")).status_code == 204
        assert (await asked.get(f"/api/agent/runs/{run_id}")).status_code == 401
        server.go.set()

        # The same person, signed in on another machine. That session reads the run and does not keep it going.
        done = await _ended(elsewhere, run_id)
        assert (done["outcome"], done["answer"]) == ("access_ended", None)
        assert done["outcomeLabel"] == "Stopped: the run could no longer read as the person who asked"
        assert [(entry["tool"], entry["ok"]) for entry in done["trail"]] == [("list_connections", False)]
        assert CONNECTION not in str(done["trail"])
        assert len(server.bodies) == 1, "nothing more was sent to the model"
        await _until(_nothing_held)
        (over,) = _records("agent.run.ended", ready.asker_id)
        assert (over["target_id"], over["outcome"]) == (run_id, "access_ended")

        # The place is free, and the person asks again where they are still signed in.
        _stands_in(monkeypatch, answers())
        assert (await _ended(elsewhere, (await _ask(elsewhere)).json()["id"]))["outcome"] == "answered"


class _Full:
    """An audit file on a volume with no room left."""

    def write(self, _: str) -> None:
        raise OSError(errno.ENOSPC, "No space left on device")

    def flush(self) -> None:
        pass


@pytest.mark.parametrize("volume", ["cannot be written", "is full"])
async def test_a_run_goes_on_when_its_start_cannot_be_recorded(ready, monkeypatch, caplog, tmp_path, volume) -> None:
    """docs/auth-design.md: a write that fails "is logged as `audit write failed` and the run reads all
    the same". A file that cannot be opened is logged so. A write that fails in a file already open is
    kept by the logging library, which says so on stderr, so that case holds the second half alone."""
    _stands_in(monkeypatch, answers())
    caplog.set_level(logging.ERROR, logger="app.core.audit")
    async with signed_in(ready.asker) as browser:
        if volume == "is full":
            handlers = audit._audit_logger(str(OPERATIONAL_TENANT_ID)).handlers
            (file,) = [handler for handler in handlers if isinstance(handler, audit._SecureTimedRotatingFileHandler)]
            monkeypatch.setattr(file, "stream", _Full())
        else:
            (tmp_path / "a-file").touch()
            monkeypatch.setattr(audit, "_audit_loggers", {})
            monkeypatch.setattr(settings, "audit_log_path", str(tmp_path / "a-file" / "audit.jsonl"))
        try:
            started = await _ask(browser)
        except OSError as fault:
            pytest.fail(f"the question was refused for its record's sake: {fault!r}")
        done = await _ended(browser, started.json()["id"])
    monkeypatch.undo()
    assert done["outcome"] == "answered" and [entry["ok"] for entry in done["trail"]] == [True]
    assert [fact["text"] for fact in done["answer"]["facts"]] == [f"{CONNECTION}: provider is jamf"]
    assert _records("agent.run.started", ready.asker_id) == _records("agent.run.ended", ready.asker_id) == []
    if volume == "cannot be written":
        failed = [record.audit_action for record in caplog.records if record.getMessage() == "audit write failed"]
        assert failed == ["agent.run.started", "agent.run.ended"]
