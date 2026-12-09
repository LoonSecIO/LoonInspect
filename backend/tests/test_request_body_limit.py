"""The request-body ceiling (app.core.middleware.RequestBodyLimitMiddleware).

Authentication is a route dependency, and FastAPI reads a route's whole body before it
solves dependencies, so the ceiling is what bounds the memory a caller with no session can
make the app spend: a body over it is refused with a 413 on its declared Content-Length
without a byte being read, and one sent without a length is cut off as soon as the bytes
read pass it.

Driven over raw ASGI so a test can count what the app takes: `receive()` hands the body
out a mebibyte at a time and counts each piece the app asks for before it has started its
answer. The real `app.main.app` needs no database for any case here: every body is
refused, or refused as not JSON, before a route runs. The webhook receiver's half, behind
a valid secret, is in test_webhook_hostile_payloads.py.
"""

from __future__ import annotations

import json

import pytest
from starlette.requests import Request
from starlette.responses import PlainTextResponse
from starlette.types import Receive, Scope, Send

from app.core.middleware import (
    MAX_REQUEST_BODY_BYTES,
    RequestBodyLimitMiddleware,
    RequestBodyTooLarge,
    request_body_too_large,
)

# On the session loop like the database suites: no case here should reach the database,
# but one that does (a route answering a body the ceiling failed to refuse) then shares the
# pool's loop instead of leaving a connection bound to a loop that has closed.
pytestmark = pytest.mark.asyncio(loop_scope="session")

MIB = 1024 * 1024
LARGE = 64 * MIB


class _Exchange:
    """One request over raw ASGI: what the app took before it answered, and the answer."""

    def __init__(self, size: int, *, declared: bool, path: str, piece: int = MIB) -> None:
        self.size, self.piece, self.path = size, piece, path
        self.remaining, self.taken = size, 0
        self.status: int | None = None
        self.headers: dict[str, str] = {}
        self.body = b""
        headers = [(b"host", b"looninspect.test"), (b"content-type", b"application/json")]
        if declared:
            headers.append((b"content-length", str(size).encode()))
        self.scope: Scope = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "https",
            "path": path,
            "raw_path": path.encode(),
            "root_path": "",
            "query_string": b"",
            "headers": headers,
            "client": ("203.0.113.9", 50000),
            "server": ("looninspect.test", 443),
        }

    async def receive(self) -> dict:
        if self.remaining <= 0:
            return {"type": "http.disconnect"}
        chunk = b" " * min(self.piece, self.remaining)
        self.remaining -= len(chunk)
        if self.status is None:
            self.taken += len(chunk)
        return {"type": "http.request", "body": chunk, "more_body": self.remaining > 0}

    async def send(self, message: dict) -> None:
        if message["type"] == "http.response.start":
            self.status = message["status"]
            self.headers = {k.decode().lower(): v.decode() for k, v in message.get("headers", [])}
        elif message["type"] == "http.response.body":
            self.body += message.get("body", b"")

    async def run(self, app) -> _Exchange:
        await app(self.scope, self.receive, self.send)
        return self

    def detail(self) -> str:
        return json.loads(self.body)["detail"]


async def _post(path: str, size: int, *, declared: bool) -> _Exchange:
    from app.main import app

    return await _Exchange(size, declared=declared, path=path).run(app)


# --- the real app --------------------------------------------------------------------------


@pytest.mark.parametrize("path", ["/api/auth/login", "/api/accounts"], ids=["sign-in", "an-admin-only-route"])
async def test_a_body_declared_over_the_ceiling_is_refused_unread(path: str) -> None:
    exchange = await _post(path, LARGE, declared=True)

    assert exchange.status == 413, exchange.body
    assert exchange.taken == 0
    assert exchange.detail() == request_body_too_large()
    # The rest of the body is never read, so the connection is not kept for another request.
    assert exchange.headers["connection"] == "close"


@pytest.mark.parametrize("path", ["/api/auth/login", "/api/accounts"], ids=["sign-in", "an-admin-only-route"])
async def test_a_body_sent_without_a_length_is_cut_off_at_the_ceiling(path: str) -> None:
    exchange = await _post(path, LARGE, declared=False)

    assert exchange.status == 413, exchange.body
    assert exchange.taken <= MAX_REQUEST_BODY_BYTES + MIB, f"{exchange.taken // MIB} MiB taken before the answer"
    assert exchange.detail() == request_body_too_large()
    assert exchange.headers["connection"] == "close"


async def test_a_jamf_webhook_declared_over_the_ceiling_is_refused_before_its_secret_is_checked() -> None:
    # Declared, so refused before the route looks the connection up; no database involved.
    exchange = await _post("/webhooks/jamf/1", LARGE, declared=True)

    assert (exchange.status, exchange.taken) == (413, 0)


async def test_the_refusal_is_logged_and_stamped_like_any_other_answer(caplog: pytest.LogCaptureFixture) -> None:
    """Innermost, so the request id and the security headers still land on the 413, and
    the container log names the reason as well as the status."""
    with caplog.at_level("WARNING", logger="app.request"):
        exchange = await _post("/api/auth/login", LARGE, declared=True)

    assert exchange.status == 413
    assert exchange.headers.get("x-request-id")
    assert exchange.headers.get("x-content-type-options") == "nosniff"
    refusal = [record for record in caplog.records if record.getMessage().startswith("request body refused")]
    assert len(refusal) == 1
    assert refusal[0].path == "/api/auth/login"
    assert refusal[0].client_ip == "203.0.113.9"
    assert refusal[0].declared_bytes == LARGE


async def test_a_body_at_the_ceiling_is_read_in_full() -> None:
    """At the ceiling, not over it: the route reads the whole body and answers for itself
    (all spaces, so a 422 for a body that is not JSON)."""
    exchange = await _post("/api/auth/login", MAX_REQUEST_BODY_BYTES, declared=False)

    assert exchange.status == 422, exchange.body
    assert exchange.taken == MAX_REQUEST_BODY_BYTES


async def test_a_route_that_takes_no_body_still_reads_none_of_one() -> None:
    """Counted as the app reads, not read ahead: a body nobody asks for is never taken."""
    exchange = await _post("/api/auth/logout", LARGE, declared=False)

    assert exchange.taken == 0
    assert exchange.status != 413


# --- the middleware on its own -------------------------------------------------------------


async def _reads_its_body(scope: Scope, receive: Receive, send: Send) -> None:
    """A plain ASGI route: no FastAPI handler stands between it and the refusal."""
    body = await Request(scope, receive).body()
    await PlainTextResponse(str(len(body)))(scope, receive, send)


async def test_a_refusal_a_plain_route_lets_escape_is_answered_by_the_middleware() -> None:
    app = RequestBodyLimitMiddleware(_reads_its_body, max_body_bytes=MIB)
    exchange = await _Exchange(8 * MIB, declared=False, path="/plain", piece=256 * 1024).run(app)

    assert exchange.status == 413
    assert exchange.taken <= MIB + 256 * 1024
    assert exchange.detail() == request_body_too_large(MIB)


async def test_a_reader_that_ignores_the_refusal_still_reads_no_further() -> None:
    attempts: list[int] = []

    async def keeps_reading(scope: Scope, receive: Receive, send: Send) -> None:
        for _ in range(8):
            try:
                await receive()
            except RequestBodyTooLarge:
                attempts.append(1)
        await PlainTextResponse("read on")(scope, receive, send)

    app = RequestBodyLimitMiddleware(keeps_reading, max_body_bytes=MIB)
    exchange = await _Exchange(8 * MIB, declared=False, path="/plain").run(app)

    assert exchange.taken == 2 * MIB, "one piece past the ceiling, and nothing after it"
    assert len(attempts) == 7
