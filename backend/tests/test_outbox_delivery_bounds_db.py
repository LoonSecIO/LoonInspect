"""One slow destination's share of a delivery pass.

`deliver_pending` is one loop over every due delivery of a tenant, and the tick walks tenants one
after another, so every second spent on one destination is a second every other destination on
the instance waits. A destination's turn in a pass ends at the first delivery to it that takes the
whole request deadline, or once it has had its share of the pass; whatever else of its was due is
left exactly as it was for the next pass, and the other destinations are reached in this one.

Real `deliver_pending`, real sockets: the endpoints are receivers this file starts on loopback
ports (permitted for a destination saved with HTTP allowed) and stops. The deadline and the share
are shortened through their module constants so a pass takes about a second. `raising=False`
keeps a checkout without the constants running the same assertions, so they fail there rather
than error. This file's own tenant, because a delivery pass attempts everything due in the
tenant it runs in.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
import uuid as uuidlib
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager

import pytest
import pytest_asyncio
from sqlalchemy import delete, select

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]

TENANT_ID = uuidlib.UUID("00000000-0000-0000-0000-00000de4d11e")
EVENT_TYPE = "device.change"
# Long enough for the shortened deadline and share, short of the forever a pass held by one
# destination used to take.
PASS_ENDS_WITHIN = 6.0
MOVED_ON = "delivery pass moved on from a slow destination"

Answer = Callable[[asyncio.StreamWriter], Awaitable[None]]


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def tenant_ready() -> None:
    from app.core.bootstrap import bootstrap_tenants
    from app.core.database import init_db, unscoped_session
    from app.models.schema import Tenant

    await init_db()
    async with unscoped_session() as db:
        await bootstrap_tenants(db)
        if await db.get(Tenant, TENANT_ID) is None:
            db.add(Tenant(id=TENANT_ID, slug="outbox-delivery-bounds", name="Outbox delivery bounds", kind="operational"))
            await db.commit()


async def _clear(db) -> None:
    from app.models.schema import Destination, EventOutbox, OutboxDelivery

    await db.rollback()
    await db.execute(delete(OutboxDelivery))
    await db.execute(delete(EventOutbox))
    await db.execute(delete(Destination))
    await db.commit()


@pytest_asyncio.fixture(loop_scope="session")
async def db(tenant_ready):
    from app.core.database import session_for_tenant

    async with session_for_tenant(TENANT_ID) as session:
        await _clear(session)
        try:
            yield session
        finally:
            await _clear(session)


@asynccontextmanager
async def _receiver(answer: Answer):
    """A receiver on a loopback port: reads each whole request, counts it, then lets `answer`
    write. Yields the URL and the list the requests are counted in."""
    hits: list[float] = []
    writers: set[asyncio.StreamWriter] = set()

    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        writers.add(writer)
        try:
            while True:  # keep-alive: a healthy receiver answers every request on the connection
                head = await reader.readuntil(b"\r\n\r\n")
                length = next(
                    (int(line.split(b":")[1]) for line in head.split(b"\r\n") if line.lower().startswith(b"content-length")),
                    0,
                )
                await reader.readexactly(length)
                hits.append(time.monotonic())
                await answer(writer)
                await writer.drain()
        except (asyncio.CancelledError, ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()

    server = await asyncio.start_server(serve, "127.0.0.1", 0)
    try:
        yield f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}/ingest", hits
    finally:
        server.close()
        for writer in writers:
            writer.close()


async def _ok(writer: asyncio.StreamWriter) -> None:
    writer.write(b'HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 11\r\n\r\n{"ok":true}')


async def _drip(writer: asyncio.StreamWriter) -> None:
    writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 100000\r\n\r\n")
    while True:
        writer.write(b" ")
        await writer.drain()
        await asyncio.sleep(0.3)


async def _slow_ok(writer: asyncio.StreamWriter) -> None:
    await asyncio.sleep(0.25)
    await _ok(writer)


async def _queue(db, receivers: dict[str, str], events: int) -> dict[str, int]:
    """One enabled webhook destination per receiver and `events` events fanned out to all of
    them. Returns the destination ids by name."""
    from app.core.outbox import enqueue_event, fan_out_pending
    from app.models.schema import Destination

    destinations = {
        name: Destination(
            name=name,
            type="generic_webhook",
            url=url,
            auth_type="none",
            enabled=True,
            subscribed_events=None,
            allow_insecure_http=True,
        )
        for name, url in receivers.items()
    }
    db.add_all(destinations.values())
    for index in range(events):
        await enqueue_event(db, EVENT_TYPE, {"event": EVENT_TYPE, "serialNumber": f"C02BOUND{index}"})
    await db.commit()
    assert await fan_out_pending(db) == events * len(receivers)
    return {name: destination.id for name, destination in destinations.items()}


async def _pass(db) -> tuple[bool, float]:
    """One real delivery pass, given `PASS_ENDS_WITHIN` to end: (ended, seconds)."""
    from app.core.outbox import deliver_pending

    started = time.monotonic()
    delivering = asyncio.create_task(deliver_pending(db))
    done, _ = await asyncio.wait({delivering}, timeout=PASS_ENDS_WITHIN)
    if not done:
        delivering.cancel()
        await asyncio.gather(delivering, return_exceptions=True)
    else:
        delivering.result()
    await db.rollback()
    return bool(done), time.monotonic() - started


async def _rows(db, destination_id: int):
    from app.models.schema import OutboxDelivery

    statement = select(OutboxDelivery).where(OutboxDelivery.destination_id == destination_id).order_by(OutboxDelivery.id)
    return (await db.execute(statement)).scalars().all()


async def test_a_destination_that_keeps_its_answer_open_does_not_hold_the_pass_from_the_others(db, monkeypatch, caplog):
    from app.core import outbox

    monkeypatch.setattr(outbox, "_EXCHANGE_SECONDS", 1.0, raising=False)
    caplog.set_level(logging.WARNING, logger="app.core.outbox")

    async with _receiver(_drip) as (held_url, held_hits), _receiver(_ok) as (healthy_url, healthy_hits):
        ids = await _queue(db, {"held": held_url, "healthy": healthy_url}, events=2)
        ended, seconds = await _pass(db)
        held, healthy = await _rows(db, ids["held"]), await _rows(db, ids["healthy"])

    assert ended, f"one destination keeping its answer open held the whole pass past {PASS_ENDS_WITHIN:.0f}s"
    assert seconds < 3.0
    # The other destination was reached in the same pass, both of its deliveries.
    assert len(healthy_hits) == 2 and [row.status for row in healthy] == ["delivered", "delivered"]
    # The held one: one attempt, recorded as a failure in the page's words, and its turn ended
    # there — its other delivery was not dialled and is exactly as it was, still due.
    assert len(held_hits) == 1
    attempted = [row for row in held if row.attempt_count]
    waiting = [row for row in held if not row.attempt_count]
    assert len(attempted) == 1 and len(waiting) == 1, [(row.attempt_count, row.status) for row in held]
    assert attempted[0].status == "pending" and attempted[0].last_error.startswith("The endpoint timed out")
    assert waiting[0].status == "pending" and waiting[0].last_attempted_at is None and waiting[0].last_error is None
    moved_on = [record for record in caplog.records if record.getMessage().startswith(MOVED_ON)]
    assert len(moved_on) == 1 and moved_on[0].destination_id == ids["held"] and moved_on[0].deliveries_left == 1


async def test_a_destination_that_answers_slowly_every_time_has_its_share_of_the_pass_and_no_more(db, monkeypatch):
    """Each answer lands inside the deadline, so no single delivery ends the turn; the share
    does. 0.25 s an answer against a 0.4 s share: two deliveries, then the rest wait."""
    from app.core import outbox

    monkeypatch.setattr(outbox, "_EXCHANGE_SECONDS", 2.0, raising=False)
    monkeypatch.setattr(outbox, "_DESTINATION_PASS_SECONDS", 0.4, raising=False)

    async with _receiver(_slow_ok) as (slow_url, slow_hits), _receiver(_ok) as (healthy_url, healthy_hits):
        ids = await _queue(db, {"slow": slow_url, "healthy": healthy_url}, events=4)
        ended, _ = await _pass(db)
        slow, healthy = await _rows(db, ids["slow"]), await _rows(db, ids["healthy"])

    assert ended
    assert len(healthy_hits) == 4 and {row.status for row in healthy} == {"delivered"}
    assert len(slow_hits) == 2, f"a destination with a 0.4 s share took {len(slow_hits)} deliveries of 0.25 s each"
    assert sorted(row.status for row in slow) == ["delivered", "delivered", "pending", "pending"]
    assert all(row.attempt_count == 0 and row.last_attempted_at is None for row in slow if row.status == "pending")
