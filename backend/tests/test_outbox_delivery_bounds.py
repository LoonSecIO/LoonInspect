"""What one delivery request may cost the outbox: a wall-clock deadline over the whole exchange,
and a bounded part of the answer, never inflated.

httpx's `timeout=` bounds each step of a request, not the request, and `client.post` reads and
decompresses the whole answer. So whatever answers at a destination's URL could keep one attempt
open for as long as it kept sending a byte inside each read timeout, or hand back a few kilobytes
of gzip that became as many megabytes as it liked — and the delivery pass is one loop for every
destination on the instance. These call the real `_attempt_delivery` against receivers this file
starts on loopback ports and stops; nothing here needs a database. The pass-level half, one slow
destination's share of a pass, is in `test_outbox_delivery_bounds_db.py`.

The deadline is shortened to one second through the module constant, so every case here takes
about a second rather than ten. `raising=False` keeps a checkout without the constant running the
same assertions, which is what makes these fail there rather than error.
"""

from __future__ import annotations

import asyncio
import gzip
import json
import time
import tracemalloc
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager

import httpx
import pytest

from app.core import outbox
from app.core.outbox import _attempt_delivery
from app.models.schema import Destination, EventOutbox

pytestmark = pytest.mark.asyncio(loop_scope="session")

EVENT_TYPE = "device.change"
DEADLINE = 1.0
# Comfortably past the shortened deadline, and well short of the ten seconds httpx's own timeout
# would wait for an answer that says nothing at all.
ENDED_WITHIN = 4.0
TIMED_OUT = "The endpoint timed out: sending this request and reading its answer took longer than"

Answer = Callable[[asyncio.StreamWriter], Awaitable[None]]


@asynccontextmanager
async def _receiver(answer: Answer):
    """A receiver on a loopback port: reads one whole request, records its head, then lets
    `answer` write whatever it writes. Yields the URL and the request heads it saw."""
    heads: list[bytes] = []
    writers: set[asyncio.StreamWriter] = set()

    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        writers.add(writer)
        try:
            head = await reader.readuntil(b"\r\n\r\n")
            length = next(
                (int(line.split(b":")[1]) for line in head.split(b"\r\n") if line.lower().startswith(b"content-length")), 0
            )
            await reader.readexactly(length)
            heads.append(head)
            await answer(writer)
            await writer.drain()
        except (asyncio.CancelledError, ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()

    server = await asyncio.start_server(serve, "127.0.0.1", 0)
    try:
        yield f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}", heads
    finally:
        server.close()
        for writer in writers:
            writer.close()


def _destination(url: str, kind: str = "generic_webhook") -> Destination:
    return Destination(name="bounds", type=kind, url=url, auth_type="none", enabled=True, subscribed_events=None)


async def _attempt(destination: Destination) -> tuple[bool, tuple[bool, str | None] | None, float]:
    """One real attempt, given `ENDED_WITHIN` to end: (ended, its verdict, seconds)."""
    event = EventOutbox(event_type=EVENT_TYPE, payload={"event": EVENT_TYPE, "serialNumber": "C02BOUNDS"})
    started = time.monotonic()
    async with httpx.AsyncClient() as client:
        attempt = asyncio.create_task(_attempt_delivery(client, destination, event))
        done, _ = await asyncio.wait({attempt}, timeout=ENDED_WITHIN)
        elapsed = time.monotonic() - started
        if not done:
            attempt.cancel()
            await asyncio.gather(attempt, return_exceptions=True)
            return False, None, elapsed
        return True, attempt.result(), elapsed


@pytest.fixture
def short_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(outbox, "_EXCHANGE_SECONDS", DEADLINE, raising=False)


async def _drip_headers(writer: asyncio.StreamWriter) -> None:
    writer.write(b"HTTP/1.1 200 OK\r\n")
    while True:
        writer.write(b"X")
        await writer.drain()
        await asyncio.sleep(0.3)


async def _drip_body(writer: asyncio.StreamWriter) -> None:
    writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 100000\r\n\r\n")
    while True:
        writer.write(b" ")
        await writer.drain()
        await asyncio.sleep(0.3)


@pytest.mark.parametrize("answer", [_drip_headers, _drip_body], ids=["headers", "body"])
async def test_an_answer_kept_open_cannot_hold_a_delivery_past_its_deadline(short_deadline, answer):
    """A byte every 0.3 s is inside every per-read timeout, so only a deadline over the whole
    exchange ends the attempt. It ends as a failure, in the words the Destinations page shows."""
    async with _receiver(answer) as (url, heads):
        ended, verdict, elapsed = await _attempt(_destination(url))
    assert ended, f"a delivery to an endpoint sending a byte every 0.3 s was still open after {elapsed:.1f}s"
    assert len(heads) == 1
    ok, error = verdict
    assert ok is False and error is not None and error.startswith(TIMED_OUT), error
    assert DEADLINE <= elapsed < DEADLINE + 1.5


async def test_an_answer_compressed_far_beyond_its_size_is_never_inflated():
    """32 MiB of zeros is about 32 kB of gzip. The request asks for no compression, and an
    answer compressed anyway is read as the bytes that arrived: one attempt holds a bounded
    part of it, and a 200 is still a delivery."""
    bomb = gzip.compress(bytes(32 * 1024 * 1024))

    async def answer(writer: asyncio.StreamWriter) -> None:
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Encoding: gzip\r\n")
        writer.write(f"Content-Length: {len(bomb)}\r\n\r\n".encode() + bomb)

    async with _receiver(answer) as (url, heads):
        tracemalloc.start()
        try:
            ended, verdict, _ = await _attempt(_destination(url))
            held = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
    assert ended and verdict == (True, None)
    assert held < 4 * 1024 * 1024, f"one attempt held {held / 2**20:.1f} MiB for {len(bomb)} bytes on the wire"
    assert b"accept-encoding: identity" in heads[0].lower()


async def test_an_endless_answer_is_read_no_further_than_the_limit():
    """A 200 followed by a body that never ends. The status already said the request landed,
    so the attempt stops reading at the limit, closes the connection, and counts the delivery."""

    async def answer(writer: asyncio.StreamWriter) -> None:
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nTransfer-Encoding: chunked\r\n\r\n")
        chunk = bytes(64 * 1024)
        while True:
            writer.write(f"{len(chunk):x}\r\n".encode() + chunk + b"\r\n")
            await writer.drain()
            await asyncio.sleep(0.01)

    async with _receiver(answer) as (url, _heads):
        ended, verdict, elapsed = await _attempt(_destination(url))
    assert ended, f"a delivery whose answer never ends was still reading it after {elapsed:.1f}s"
    assert verdict == (True, None)
    assert elapsed < 2.0


def _bulk_answer(items: int) -> bytes:
    item = {"create": {"_index": "logs-looninspect.events-default", "_id": "x" * 20, "result": "created", "status": 201}}
    return json.dumps({"took": 3, "errors": False, "items": [item] * items}).encode()


async def test_an_elastic_answer_longer_than_its_limit_fails_the_delivery_unchecked():
    """Elastic's answer is the one body a delivery reads, for the per-document `errors` flag.
    Read only in part, that flag cannot be trusted, so the delivery fails, retries, and says why;
    an ordinary answer is still read whole and counted."""
    answers = {"ordinary": _bulk_answer(1), "overlong": _bulk_answer(20_000)}
    assert len(answers["overlong"]) > 2 * 1024 * 1024  # past the 1 MiB floor; the request is about 1 kB
    seen: dict[str, tuple[bool, str | None]] = {}
    for name, body in answers.items():

        async def answer(writer: asyncio.StreamWriter, body: bytes = body) -> None:
            writer.write(f"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n".encode())
            writer.write(body)

        async with _receiver(answer) as (url, _heads):
            ended, verdict, _ = await _attempt(_destination(url, kind="elastic"))
        assert ended
        seen[name] = verdict
    assert seen["ordinary"] == (True, None)
    ok, error = seen["overlong"]
    assert ok is False and error is not None, error
    assert "could not be checked" in error and "response body withheld" in error, error
